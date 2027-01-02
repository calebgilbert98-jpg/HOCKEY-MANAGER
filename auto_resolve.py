"""Auto-resolution for game-stopping blockers.

Every day-advance blocker gets a smart "Auto" option that resolves it using
real hockey logic. The cardinal rule: NEVER expose valuable players to
waivers. A valuable player is young, highly-rated, or on a good contract --
demoting them risks losing them for nothing.

Safety hierarchy for demotions:
  1. Waiver-exempt players (no risk) -- prefer lowest overall first
  2. Injured players -> LTIR/IR (no risk, keeps them in org)
  3. Waiver-eligible but LOW value (old, low-rated, replaceable)
  4. NEVER: waiver-eligible + high value (young star, top-6 F, top-4 D)

Paper transactions (cap fix step 3): when the club sits at the dressed
18+2 minimum, no standalone demotion is legal -- the real NHL move is
demote-a-waiver-safe-player + recall-a-cheaper-AHL-body in one breath.
The recall fills the exact slot the demotion opens, so the dressed
minimum never breaks mid-move.

If no safe move exists, the auto option reports why instead of making
a bad move. The user can always resolve manually.
"""

from waiver_logic import is_waiver_eligible
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).


def _player_overall(p):
    """Real overall for value judgments.

    Player has no ``overall`` attribute (overall_rating() is the method);
    the old getattr defaulted every generated player to 50, which made
    90-overall stars look like replacement-level depth and classified
    them as safe waiver demotions -- exactly what the safety rules
    forbid.
    """
    try:
        _or = getattr(p, 'overall_rating', None)
        if callable(_or):
            return float(_or() or 50)
    except Exception:
        pass
    try:
        return float(getattr(p, 'overall', 50) or 50)
    except Exception:
        return 50.0


def _player_value(p):
    """Rough trade/waiver-claim value: higher = more likely to be claimed.
    Considers overall, age (young = valuable), and role."""
    overall = _player_overall(p)
    try:
        age = int(getattr(p, 'age', 30) or 30)
    except Exception:
        age = 30
    # Young high-overall players are the most valuable (would be claimed)
    age_factor = max(0.5, 1.5 - (age - 20) * 0.05)  # 20yo=1.5x, 30yo=1.0x, 40yo=0.5x
    return overall * age_factor


def _is_safe_demotion(p):
    """True if demoting this player risks nothing.
    Safe = waiver-exempt (no waivers needed) OR low value (won't be claimed)."""
    try:
        if not is_waiver_eligible(p):
            return True  # Exempt -- no waivers, no risk
    except Exception:
        pass
    # Waiver-eligible but low value: unlikely to be claimed
    return _player_value(p) < 55.0


def _is_valuable_waiver_eligible(p):
    """True if demoting this player would risk losing a good player.
    These players must NEVER be auto-demoted."""
    try:
        eligible = is_waiver_eligible(p)
    except Exception:
        eligible = True  # Unknown -> assume eligible (safe side)
    if not eligible:
        return False
    return _player_value(p) >= 65.0


def rank_demotion_candidates(players):
    """Sort players for demotion: safest first.
    Returns (safe_list, risky_list). Safe = auto-demote OK.
    Risky = a waiver-eligible man somebody would claim."""
    safe, risky = [], []
    for p in players:
        (safe if _is_safe_demotion(p) else risky).append(p)
    # Safest first: waiver-exempt before low-value eligible,
    # then lowest overall within each group
    def _key(p):
        try:
            exempt = not is_waiver_eligible(p)
        except Exception:
            exempt = False
        ov = _player_overall(p)
        return (0 if exempt else 1, ov)
    safe.sort(key=_key)
    # Riskiest last (for display): highest value first
    risky.sort(key=_player_value, reverse=True)
    return safe, risky


def auto_choose_captains(team):
    """Pick C and 2 As using real logic: leadership + tenure + role.
    Prefers veterans with high leadership. Never picks a rookie or
    a player likely to be traded/demoted."""
    try:
        skaters = [p for p in getattr(team, 'roster', [])
                   if getattr(p, 'primary_position', None) is not None
                   and 'goalie' not in str(getattr(p, 'primary_position', '')).lower()]
        if not skaters:
            return None, "No skaters on roster"
    except Exception:
        return None, "Could not read roster"

    def _score(p):
        try:
            leadership = float(getattr(p, 'leadership', 50) or 50)
        except Exception:
            leadership = 50.0
        try:
            age = int(getattr(p, 'age', 25) or 25)
        except Exception:
            age = 25
        overall = _player_overall(p)
        try:
            gp = int(getattr(p, 'nhl_games_played', 0) or 0)
        except Exception:
            gp = 0
        # Veterans with leadership and games played score highest
        # Peak captain age is 28-34; rookies (under 23, <100 GP) are excluded
        if age < 23 and gp < 100:
            return -1
        age_score = 10 - abs(age - 30) * 0.5  # Peak at 30
        return leadership * 0.5 + overall * 0.2 + age_score + min(gp / 50.0, 10)

    ranked = sorted(skaters, key=_score, reverse=True)
    ranked = [p for p in ranked if _score(p) > 0]
    if len(ranked) < 3:
        return None, f"Not enough eligible skaters ({len(ranked)})"
    captain = ranked[0]
    alternates = ranked[1:3]
    # O-3: apply the picks here too (idempotent -- callers that apply
    # manually just repeat a no-op). Direct callers previously got picks
    # that were never set on the players.
    try:
        for _p in getattr(team, 'roster', []) or []:
            if getattr(_p, 'captaincy', '') in ('C', 'A'):
                _p.captaincy = ''
        captain.captaincy = 'C'
        for _a in alternates:
            _a.captaincy = 'A'
    except Exception:
        pass
    return (captain, alternates), None


def auto_fix_roster_limit(team, over_by):
    """Demote `over_by` players using waiver-safe logic.
    Returns (demoted_list, error_msg). Never demotes valuable
    waiver-eligible players, and never demotes a player whose removal
    would leave the club unable to dress 18+2 -- that caused the
    dress_minimum <-> roster_limit_23 ping-pong (demote a skater to
    clear 23, dress_minimum re-fires, auto-recall pushes back over 23,
    repeat until the calendar freezes forever)."""
    try:
        # Deferred: roster_limits imports this module lazily too.
        from roster_limits import would_break_dress_minimum
    except Exception:
        would_break_dress_minimum = None
    try:
        roster = list(getattr(team, 'roster', []) or [])
    except Exception:
        return [], "Could not read roster"
    # Only consider active roster players (not already in minors/IR)
    candidates = [p for p in roster
                  if not getattr(p, 'is_injured', False)
                  and str(getattr(p, 'ir_status', None)
                          or "None") == "None"]
    safe, risky = rank_demotion_candidates(candidates)
    # Walk the safe list in rank order, skipping anyone whose removal --
    # on top of already-chosen demotions -- would break the dressed
    # lineup minimum. The check is cumulative: removing several players
    # at once compounds, so test demoted+[p] each step.
    demoted = []
    for p in safe:
        if len(demoted) >= over_by:
            break
        try:
            if (would_break_dress_minimum is not None
                    and would_break_dress_minimum(team, demoted + [p])):
                continue
        except Exception:
            pass
        demoted.append(p)
    if len(demoted) < over_by:
        names = ", ".join(getattr(p, 'full_name', '?') for p in risky[:3])
        return demoted, (
            f"Only {len(demoted)} safe demotion(s) available without "
            f"breaking the dressed lineup, need {over_by}. "
            f"Remaining players ({names}) are too valuable to risk on "
            f"waivers. IR the injured first, then resolve manually."
        )
    return demoted, None


def auto_run_practice(team, app=None):
    """Coach runs practice: for each player, pick the best drill type
    based on position needs and weakest attributes, with intensity
    matched to fatigue/age/injury. Uses real coaching staff via
    execute_practice(team=...).

    Smart logic:
      - Young players: develop weakest key attributes (moderate+ intensity)
      - Veterans: maintenance (conditioning, hockey IQ, light-moderate)
      - Centers weak on draws: faceoffs
      - Goalies: goalie-specific focus
      - High fatigue or injured: light or skip
    Returns (sessions_run, error_msg)."""
    try:
        PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
        PracticeIntensity = importlib.import_module("enhanced_practice_system").PracticeIntensity
    except Exception as e:
        return 0, f"Practice system unavailable: {e}"
    try:
        roster = [p for p in (getattr(team, 'roster', None) or [])
                  if not getattr(p, 'is_injured', False)]
    except Exception:
        return 0, "Could not read roster"
    if not roster:
        return 0, "No healthy players available"

    # We need a practice engine instance. PracticeEngine is the real
    # headless-safe engine (no tkinter); the old PracticeSystem name
    # never existed, and instantiating the ctk PracticeCenterView as a
    # fallback only ever failed (a Team is not a tkinter master).
    try:
        PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
        ps = PracticeEngine()
    except Exception as e:
        return 0, f"Could not init practice system: {e}"

    def _attr(p, name, default=50):
        try:
            return float(getattr(p, name, default) or default)
        except Exception:
            return float(default)

    def _is_goalie(p):
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    def _is_center(p):
        try:
            pos = str(getattr(p, 'primary_position', '')).lower()
            return 'center' in pos or pos.strip() == 'c'
        except Exception:
            return False

    def _is_defense(p):
        try:
            pos = str(getattr(p, 'primary_position', '')).lower()
            return 'defens' in pos or pos.strip() == 'd'
        except Exception:
            return False

    sessions = 0
    for p in roster:
        try:
            age = int(getattr(p, 'age', 25) or 25)
        except Exception:
            age = 25
        try:
            fatigue = float(ps.get_player_history(p.id).current_fatigue or 0)
        except Exception:
            fatigue = 0

        # Pick drill type by biggest weakness in role-relevant attributes
        if _is_goalie(p):
            # Goalies: weakest of the key goalie attributes
            cands = [
                (PracticeType.POSITION, _attr(p, 'goaltending', 50)),
                (PracticeType.DEFENSE, _attr(p, 'rebound_control', 50)),
                (PracticeType.SHOOTING, _attr(p, 'glove_hand', 50)),
                (PracticeType.SKATING, _attr(p, 'agility', 50)),
                (PracticeType.HOCKEY_IQ, _attr(p, 'positioning', 50)),
            ]
        elif _is_defense(p):
            cands = [
                (PracticeType.DEFENSE, _attr(p, 'defensive_awareness', 50)),
                (PracticeType.CHECKING, _attr(p, 'checking', 50)),
                (PracticeType.PASSING, _attr(p, 'passing', 50)),
                (PracticeType.SKATING, _attr(p, 'skating', 50)),
            ]
        else:  # Forwards
            cands = [
                (PracticeType.SHOOTING, _attr(p, 'shooting', 50)),
                (PracticeType.SKATING, _attr(p, 'skating', 50)),
                (PracticeType.PASSING, _attr(p, 'passing', 50)),
            ]
            if _is_center(p):
                cands.append(
                    (PracticeType.FACEOFFS, _attr(p, 'faceoffs', 50)))
        # Veterans: maintenance focus overrides development
        if age >= 32:
            cands = [
                (PracticeType.CONDITIONING, _attr(p, 'endurance', 50)),
                (PracticeType.HOCKEY_IQ,
                 _attr(p, 'offensive_awareness', 50)),
            ] + cands
        # Pick the weakest attribute's drill
        cands.sort(key=lambda x: x[1])
        drill = cands[0][0]

        # Pick intensity: young + fresh = harder; old/tired = lighter
        if fatigue > 70:
            intensity = PracticeIntensity.LIGHT
        elif age >= 34 or fatigue > 50:
            intensity = PracticeIntensity.MODERATE
        elif age <= 24 and fatigue < 30:
            intensity = PracticeIntensity.INTENSE
        else:
            intensity = PracticeIntensity.MODERATE

        try:
            can, _why = ps.can_practice(p, drill, intensity)
            if not can:
                # Fall back to light if the chosen intensity isn't allowed
                intensity = PracticeIntensity.LIGHT
                can, _why = ps.can_practice(p, drill, intensity)
            if can:
                ps.execute_practice(p, drill, intensity, team=team)
                sessions += 1
        except Exception:
            continue

    if sessions == 0:
        return 0, "No practice sessions could be run"
    return sessions, None
def auto_fix_salary_cap(team, over_amount, incoming=None):
    """Shed salary via releases (unsigned players), LTIR (eligible injured
    players) and safe demotions.

    `incoming`: players about to JOIN the active roster (e.g. an LTIR
    activation planned right after the shed -- Copilot PR #13 F6). They
    count toward the dressed 18+2 minimum in the demotion guards, so a
    demotion backfilled by the pending activation is correctly allowed.

    Uses the game's real cap accounting (salary_cap_system), so the
    predicted relief matches what cap_breakdown() shows after the moves
    are applied:

    - Release relief = full hit (no contract = no burial rule). Unsigned
      players (years_remaining == 0) count against the cap until the GM
      acts; releasing them is zero-risk (no buyout, no waivers, no NMC)
      and clears "phantom" overages LTIR/demotions cannot touch.
    - LTIR relief = max(0, hit - cap_space_at_placement), predicted exactly
      the way ir_system.place_on_ltir() computes it at apply time. The
      club is over the cap here, so space is normally $0 and relief is the
      full hit.
    - Demote relief = active-roster hit MINUS the player's minor-league
      charge (burial rule: a one-way deal in the AHL only sheds the
      $1.225M burial exemption; a two-way deal sheds everything). The old
      code used a ``cap_hit`` attribute that does not exist on Player, so
      every move computed $0 of relief and the auto-fix silently did
      nothing -- the day-advance blocker it was supposed to clear could
      never clear.

    Safety rules (unchanged): waiver-exempt players first, then low-value
    waiver-eligible; NMC players are never demoted; injured players are
    never demoted; demotions stop before breaking the dressed 18+2
    minimum; emergency fillers are skipped (their charge is already
    excluded from the compliance check, so demoting them frees nothing).
    Valuable waiver-eligible players are never risked on waivers.

    Step 3 (demote+recall paper transactions): when the club sits at the
    dressed 18+2 minimum, EVERY standalone demotion breaks the lineup
    floor, so Step 2 finds nothing even for a $1 overage -- and the day
    gate deadlocks forever (2026-10-08: the 5-year sim froze 200 days
    $170k over with five safe demotion candidates on the roster). The
    real NHL move is the paper transaction: send a waiver-safe player
    down and recall a cheaper AHL body in the same breath. Net shed =
    demoted shed - recalled net add; the dressed minimum never breaks
    because the recall fills the exact slot the demotion opens (verified
    via would_break_dress_minimum with incoming=[q]). Biggest net first
    (fewest moves -- the Step 2 "biggest shed first" philosophy extended
    to pairs; ties break by safety rank, then cheapest recall).

    Returns (moves, err): moves is [('release'|'ltir'|'demote', player,
    predicted_relief_dollars), ...] plus [('demote_recall', (p, q),
    predicted_net_relief)] for apply_cap_fix_moves(); err is None
    when the moves cover over_amount, otherwise a plain-language reason
    naming the actual constraint (locked dollars, NMCs, ineligible
    injuries, no covering demote+recall pair). Partial moves are still
    returned so the caller can make real progress and re-check.
    """
    try:
        over_amount = float(over_amount or 0)
    except Exception:
        over_amount = 0.0
    if over_amount <= 0:
        return [], None
    try:
        roster = list(getattr(team, 'roster', []) or [])
    except Exception:
        return [], "Could not read roster"
    # Deferred imports: roster_limits imports this module lazily, so keep
    # the module import light and cycle-free.
    try:
        from salary_cap_system import (
            _active_roster_hit, minor_league_cap_charge, DEFAULT_CAP)
    except Exception:
        return [], "Cap accounting unavailable (salary_cap_system)"
    try:
        import ir_system as _irs
    except Exception:
        _irs = None
    try:
        from roster_limits import (would_break_dress_minimum,
                                   is_emergency_filler)
    except Exception:
        would_break_dress_minimum = None
        is_emergency_filler = None

    def _hit(p):
        try:
            return int(_active_roster_hit(p) or 0)
        except Exception:
            return 0

    def _shed_of(p):
        """Real dollars freed by demoting p to the AHL (burial rule)."""
        try:
            return max(0,
                       int(_active_roster_hit(p) or 0)
                       - int(minor_league_cap_charge(p) or 0))
        except Exception:
            return 0

    def _is_nmc(p):
        try:
            return bool(getattr(getattr(p, 'contract', None),
                                'no_movement_clause', False))
        except Exception:
            return False

    def _is_filler(p):
        if is_emergency_filler is None:
            return False
        try:
            return bool(is_emergency_filler(p))
        except Exception:
            return False

    def _on_any_ir(p):
        if _irs is None:
            return False
        try:
            return bool(_irs.is_on_any_ir(p))
        except Exception:
            return False

    moves = []
    covered = 0.0
    ltir_ineligible = []

    # -- Step 0: release unsigned players (expired contracts).
    # A player with years_remaining == 0 is not under contract -- they
    # count against the cap only until the GM acts (re-sign or move on).
    # Releasing them is zero-risk: no buyout penalty, no waiver exposure,
    # no NMC issue. This clears "phantom" overages that LTIR/demotions
    # cannot touch. (2026-10-08: 5-year sim froze $0.90M over because a
    # single unsigned player counted against the cap and no safe move
    # existed to shed it.)
    #
    # Scan BOTH roster and ahl_roster: an unsigned player on a one-way AHL
    # deal still counts (hit - burial exemption) via minor_league_cap_charge,
    # which also ignores years_remaining. Same phantom-overage freeze, one
    # list over.
    #
    # Sort cheapest-first: shed minimum talent. If a $1M unsigned player
    # covers the overage, don't release the $8M star.
    def _is_unsigned(p):
        # Match the blocker's definition (game_manager.py): years_remaining
        # == 0. A missing contract (None) has $0 AAV and is skipped by the
        # relief gate below anyway.
        try:
            c = getattr(p, "contract", None)
            if c is None:
                return False
            return int(getattr(c, "years_remaining", 1) or 0) == 0
        except Exception:
            return False

    def _release_relief(p, on_ahl):
        # NHL roster: full hit clears. AHL: the minor-league charge clears
        # (burial rule -- one-way deals keep hit minus exemption).
        try:
            if on_ahl:
                return int(minor_league_cap_charge(p) or 0)
            return _hit(p)
        except Exception:
            return 0

    _unsigned = []
    try:
        _ros = list(getattr(team, 'roster', None) or [])
    except Exception:
        _ros = []
    try:
        _ahl_list = list(getattr(team, 'ahl_roster', None) or [])
    except Exception:
        _ahl_list = []
    for p in _ros:
        if _is_unsigned(p) and not _is_filler(p):
            _unsigned.append((p, False))
    for p in _ahl_list:
        if _is_unsigned(p) and not _is_filler(p):
            _unsigned.append((p, True))
    # Cheapest first -- minimum talent shed. Emergency fillers excluded:
    # their charge is already excluded from the compliance check, so
    # releasing one frees $0 in reality.
    _unsigned.sort(key=lambda t: _release_relief(t[0], t[1]))
    for p, _on_ahl in _unsigned:
        if covered >= over_amount:
            break
        # Dressed-minimum guard (NHL roster only; unsigned players are never
        # in the dressed pool anyway since has_active_contract is False,
        # but keep the guard for safety).
        if not _on_ahl:
            try:
                if (would_break_dress_minimum is not None
                        and would_break_dress_minimum(
                            team, [p], incoming=incoming)):
                    continue
            except Exception:
                pass
        _relief = _release_relief(p, _on_ahl)
        if _relief <= 0:
            continue
        moves.append(('release', p, _relief))
        covered += _relief
    _chosen = {id(p) for _, p, _ in moves}

    # -- Step 1: LTIR for eligible injured players (no risk, real relief).
    # place_on_ltir() snapshots cap space at placement; releases run first
    # (Step 0) so the phantom overage clears before the snapshot. In the
    # over-cap regime space is 0 either way, so predicted relief (full hit)
    # matches applied relief. LTIRs must be applied before any demotion
    # for the snapshot to match.
    if _irs is not None:
        try:
            # Gate-basis space at placement, mirroring place_on_ltir:
            # effective ceiling - gate charge, plus the release relief
            # Step 0 already planned (releases apply before LTIR).
            from salary_cap_system import cap_headroom as _chr_ar
            _space = max(0, int(_chr_ar(team) or 0) + int(covered))
        except Exception:
            _space = 0
        for p in roster:
            if covered >= over_amount:
                break
            if id(p) in _chosen:
                continue
            try:
                _ok, _why = _irs.eligible_for_ltir(p)
            except Exception:
                _ok, _why = False, ""
            if not _ok:
                if bool(getattr(p, 'is_injured', False)):
                    ltir_ineligible.append((p, _why))
                continue
            _relief = max(0, _hit(p) - _space)
            if _relief <= 0:
                continue
            moves.append(('ltir', p, _relief))
            covered += _relief
            _space += _relief  # ceiling rises by relief for the next LTIR
    _chosen = {id(p) for _, p, _ in moves}

    _pair_demoted, _pair_recalled = [], []

    # -- Step 2: safe demotions, biggest REAL shed first.
    candidates = [p for p in roster
                  if id(p) not in _chosen
                  and not bool(getattr(p, 'is_injured', False))
                  and not _on_any_ir(p)
                  and not _is_nmc(p)
                  and not _is_filler(p)]
    try:  # a computer club keeps enough men at each position
        from roster_limits import _human_managed, can_spare
        if not _human_managed(team):
            candidates = [p for p in candidates if can_spare(team, p)]
    except Exception:
        pass
    safe, risky = rank_demotion_candidates(candidates)
    safe.sort(key=_shed_of, reverse=True)
    demoted = []
    dress_skipped = 0
    for p in safe:
        if covered >= over_amount:
            break
        _shed = _shed_of(p)
        if _shed <= 0:
            continue
        try:
            if (would_break_dress_minimum is not None
                    and would_break_dress_minimum(
                        team, demoted + [p], incoming=incoming)):
                dress_skipped += 1
                continue
        except Exception:
            pass
        moves.append(('demote', p, _shed))
        demoted.append(p)
        covered += _shed

    _pair_exhausted = False
    _demote_pair_cands = []
    _recall_pool = []
    if covered < over_amount:
        # -- Step 3: demote+recall paper transactions (see docstring).
        # Refresh _chosen: Step 2 appended demotions to moves without
        # refreshing the id set. demote_recall moves carry a (p, q) pair.
        _chosen = set()
        for _k, _pl, _ch in moves:
            if isinstance(_pl, (tuple, list)):
                _chosen.update(id(_x) for _x in _pl)
            else:
                _chosen.add(id(_pl))
        try:
            from roster_limits import recall_candidates as _recall_cands
        except Exception:
            _recall_cands = None

        def _is_goalie_pos(p):
            from position_utils import is_goalie as _shared_is_goalie
            return _shared_is_goalie(p)

        def _recall_net_add(q):
            """Cap dollars a recall ADDS: NHL hit minus the minor-league
            charge it already carried (exact compliance delta)."""
            try:
                return (int(_active_roster_hit(q) or 0)
                        - int(minor_league_cap_charge(q) or 0))
            except Exception:
                return None

        _recall_pool = []
        if _recall_cands is not None:
            try:
                # recall_candidates already enforces: healthy, under
                # contract, not a filler, no ahl recall block. Take the
                # eligible SET (we re-sort by cost ourselves).
                _recall_pool = [q for q in _recall_cands(team)
                                if id(q) not in _chosen]
            except Exception:
                _recall_pool = []
        _pair_demoted, _pair_recalled = [], []
        _demote_pair_cands = [p for p in safe
                              if id(p) not in _chosen and _shed_of(p) > 0]
        # Safety-rank order for tie-breaks: rank_demotion_candidates put
        # waiver-exempt first, lowest overall first.
        _safe_idx = {id(p): i for i, p in enumerate(safe)}
        while covered < over_amount:
            # Biggest net first: fewest moves to cover (the Step 2
            # "biggest shed first" philosophy). Every valid pair has
            # positive net and consumes one demote candidate + one
            # recall, so the loop always terminates.
            _best = None  # ((-net, safe_rank, recall_add), p, q)
            for p in _demote_pair_cands:
                if id(p) in _chosen:
                    continue
                _shed = _shed_of(p)
                if _shed <= 0:
                    continue
                _p_goalie = _is_goalie_pos(p)
                for q in _recall_pool:
                    if id(q) in _chosen:
                        continue
                    # Same slot type: a skater out + goalie in (or vice
                    # versa) breaks the 18+2 split the dress check guards.
                    if _is_goalie_pos(q) != _p_goalie:
                        continue
                    _add = _recall_net_add(q)
                    if _add is None or _add < 0:
                        continue
                    _net = _shed - _add
                    if _net <= 0:
                        continue
                    try:
                        if (would_break_dress_minimum is not None
                                and would_break_dress_minimum(
                                    team,
                                    demoted + _pair_demoted + [p],
                                    incoming=(list(incoming or [])
                                              + _pair_recalled + [q]))):
                            continue
                    except Exception:
                        pass
                    _key = (-_net, _safe_idx.get(id(p), 999), _add)
                    if _best is None or _key < _best[0]:
                        _best = (_key, p, q)
            if _best is None:
                _pair_exhausted = True
                break
            _, _p, _q = _best
            _net = _shed_of(_p) - _recall_net_add(_q)
            moves.append(('demote_recall', (_p, _q), _net))
            _chosen.add(id(_p))
            _chosen.add(id(_q))
            _pair_demoted.append(_p)
            _pair_recalled.append(_q)
            covered += _net

    if covered < over_amount:
        # -- Step 4: escalation shed (seed202 LTIR softlock, 2032-01-15).
        # Waiver-safe moves alone deadlocked Toronto: raw $127.2M vs
        # $124.8M cap, healed LTIR relief $11.7M leaving a ~$2.4M
        # shortfall, exactly 18+2 dressable, AHL holding only unsigned
        # bodies (no paper pair), and the one safe demotion shedding
        # only the $1.225M burial exemption. Every other movable dollar
        # sat in depth deals the _player_value age factor scored as
        # "valuable" (55-59 OVR, trade value ~10 pick-points). A real
        # GM waives that depth, buys out buried money, or demotes a
        # buried one-way deal -- in that order -- rather than parking a
        # healed star on LTIR forever. Escalation is trade-value gated
        # so genuinely valuable contracts (the locked-team invariant)
        # are still never touched: only replacement-level value moves.
        # Beta8 (seed6606, 2027-02-09): the gates below were written
        # for the pre-re-anchor pick-point scale (55-59 OVR depth
        # ~10). The 2026-12-24 re-anchor prices 64-OVR depth at ~300
        # and a 70-OVR starter at ~600 before age/term multipliers,
        # so <=50/<=150 matched NOBODY on a real roster (Edmonton
        # minimum was 207) and escalation was dead code -- a $400k
        # shortfall dead-ended headless advance. Gates recalibrated
        # to the current scale with an overall ceiling so a long
        # term multiplier cannot make depth untouchable, nor a short
        # term make a starter look cheap.
        _chosen = set()
        for _k, _pl, _ch in moves:
            if isinstance(_pl, (tuple, list)):
                _chosen.update(id(_x) for _x in _pl)
            else:
                _chosen.add(id(_pl))
        _tv_cache = {}

        def _trade_value(p):
            if id(p) not in _tv_cache:
                try:
                    from trade_engine import player_trade_value as _ptv
                    _tv_cache[id(p)] = int(_ptv(p, perceiver_team=team) or 0)
                except Exception:
                    # Fallback on the current pick-point scale:
                    # replacement-level overall == low value.
                    _tv_cache[id(p)] = (300 if _player_overall(p) <= 65
                                        else 9999)
            return _tv_cache[id(p)]

        # Current-scale gates (see above): ~65-OVR depth with term
        # prices 300-500; a 70-OVR starter starts at ~600.
        _ESC_TV_MAX = 500        # 4a/4c replacement-level
        _ESC_OVR_MAX = 67
        _ESC_DEMOTE_TV_MAX = 750  # 4d modest-value burial shed
        _ESC_DEMOTE_OVR_MAX = 70

        def _buyout_savings(p, charge_now):
            try:
                c = getattr(p, "contract", None)
                if c is None or bool(getattr(c, "entry_level", False)):
                    return 0
                if bool(getattr(c, "no_movement_clause", False)) or bool(
                        getattr(c, "no_trade_clause", False)):
                    return 0
                if _player_overall(p) >= 86:
                    return 0
                from buyout_math import buyout_schedule
                _tot, _annual, _yrs, _rows = buyout_schedule(p)
                if not _rows:
                    return 0
                return max(0, int(charge_now) - int(_annual))
            except Exception:
                return 0

        _esc_out = []       # dressable players escalation removes
        _pair_out = list(_pair_demoted)
        _pair_in = list(_pair_recalled)

        def _esc_dress_ok(p):
            # Healed-IR / AHL players are not dressable: removing them
            # cannot break 18+2. Dressable removals stay cumulative-
            # guarded with the pending activation + paper recalls in.
            try:
                if _on_any_ir(p):
                    return True
                if would_break_dress_minimum is None:
                    return True
                return not would_break_dress_minimum(
                    team, demoted + _pair_out + _esc_out + [p],
                    incoming=(list(incoming or []) + _pair_in))
            except Exception:
                return True

        # 4a. Waive-and-assign low trade-value depth (incl. healed IR:
        # a healthy player stashed on IR is movable once activated;
        # apply clears the IR flag on assignment). Lowest value first,
        # biggest shed breaks ties -- fewest bodies moved.
        _waive_cands = [p for p in roster
                        if id(p) not in _chosen
                        and not bool(getattr(p, "is_injured", False))
                        and not _is_nmc(p)
                        and not _is_filler(p)
                        and not bool(getattr(p, "on_waivers", False))
                        and _shed_of(p) > 0
                        and _trade_value(p) <= _ESC_TV_MAX
                        and _player_overall(p) <= _ESC_OVR_MAX]
        _waive_cands.sort(key=lambda p: (_trade_value(p), -_shed_of(p)))
        for p in _waive_cands:
            if covered >= over_amount:
                break
            if not _esc_dress_ok(p):
                continue
            moves.append(("waive_demote", p, _shed_of(p)))
            _chosen.add(id(p))
            if not _on_any_ir(p):
                _esc_out.append(p)
            covered += _shed_of(p)

        # 4b. Buy out buried AHL money: dead cap cheaper than the
        # buried charge, zero dress impact.
        if covered < over_amount:
            _buried = []
            for p in _ahl_list:
                if id(p) in _chosen or _is_filler(p):
                    continue
                try:
                    _chg = int(minor_league_cap_charge(p) or 0)
                except Exception:
                    _chg = 0
                _sav = _buyout_savings(p, _chg) if _chg > 0 else 0
                if _sav > 0:
                    _buried.append((p, _sav))
            _buried.sort(key=lambda t: (_trade_value(t[0]), -t[1]))
            for p, _sav in _buried:
                if covered >= over_amount:
                    break
                moves.append(("buyout", p, _sav))
                _chosen.add(id(p))
                covered += _sav

        # 4c. Buy out low trade-value roster/IR deals when assignment
        # shed (burial rule) is not enough on its own.
        if covered < over_amount:
            _bo_cands = []
            for p in roster:
                if id(p) in _chosen or _is_filler(p):
                    continue
                if bool(getattr(p, "is_injured", False)):
                    continue  # never buy out a hurt player mid-injury
                if (_trade_value(p) > _ESC_TV_MAX
                        or _player_overall(p) > _ESC_OVR_MAX):
                    continue
                _sav = _buyout_savings(p, _hit(p))
                if _sav > 0:
                    _bo_cands.append((p, _sav))
            _bo_cands.sort(key=lambda t: (_trade_value(t[0]), -t[1]))
            for p, _sav in _bo_cands:
                if covered >= over_amount:
                    break
                if not _esc_dress_ok(p):
                    continue
                moves.append(("buyout", p, _sav))
                _chosen.add(id(p))
                if not _on_any_ir(p):
                    _esc_out.append(p)
                covered += _sav

        # 4d. Demote buried one-way deals of modest value: assignment
        # sheds only the burial exemption, but $1.225M is real money
        # when the shortfall is that size. Trade-value ceiling keeps
        # core pieces off the wire.
        if covered < over_amount:
            _dem_cands = [p for p in roster
                          if id(p) not in _chosen
                          and not bool(getattr(p, "is_injured", False))
                          and not _is_nmc(p)
                          and not _is_filler(p)
                          and not bool(getattr(p, "on_waivers", False))
                          and _shed_of(p) > 0
                          and _trade_value(p) <= _ESC_DEMOTE_TV_MAX
                          and _player_overall(p) <= _ESC_DEMOTE_OVR_MAX]
            _dem_cands.sort(key=lambda p: (_trade_value(p), -_shed_of(p)))
            for p in _dem_cands:
                if covered >= over_amount:
                    break
                if not _esc_dress_ok(p):
                    continue
                moves.append(("waive_demote", p, _shed_of(p)))
                _chosen.add(id(p))
                if not _on_any_ir(p):
                    _esc_out.append(p)
                covered += _shed_of(p)

        # 4e. Last-resort waive-and-assign (beta8 seed6606 class):
        # every cheaper valve exhausted and the day still cannot
        # advance. A real GM waives his lowest-value movable contract
        # rather than forfeit the calendar; headless advance has no
        # trade desk to fall back on. Bounded hard: never NMC, never
        # injured/IR-parked money that is not healed, never a
        # franchise/core piece (overall ceiling 79 -- waiver_logic
        # never waives 86+, cap casualties top out at 74; 75-79 is
        # reached only here, lowest trade value first, only enough
        # bodies to cover the shortfall, dress minimum intact).
        # The locked-team invariant (all-82+ roster) still fails
        # closed with the named constraint below.
        if covered < over_amount:
            _last = [p for p in roster
                     if id(p) not in _chosen
                     and not bool(getattr(p, "is_injured", False))
                     and not _is_nmc(p)
                     and not _is_filler(p)
                     and not bool(getattr(p, "on_waivers", False))
                     and _shed_of(p) > 0
                     and _player_overall(p) <= 79]
            _last.sort(key=lambda p: (_trade_value(p), -_shed_of(p)))
            for p in _last:
                if covered >= over_amount:
                    break
                if not _esc_dress_ok(p):
                    continue
                moves.append(("waive_demote", p, _shed_of(p)))
                _chosen.add(id(p))
                if not _on_any_ir(p):
                    _esc_out.append(p)
                covered += _shed_of(p)

        # 4f. Final escalation (P8 seed1717 LTIR softlock,
        # 2031-01-02): every dress-safe valve exhausted and the
        # shortfall is still huge -- Toronto needed $18.95M to
        # activate a healed $20.5M LTIR star after spending his
        # relief, roster exactly at the dress minimum, so 4a-4e
        # freed $4.3M then nothing and the calendar deadlocked
        # forever. A real GM trades/waives real contracts here;
        # headless/auto-shed has no trade desk, so waive-and-assign
        # (or buy out, when assignment shed is burial-capped and
        # buyout savings are far larger) the most cap-efficient
        # movable contracts -- lowest trade value per dollar shed
        # first -- ignoring the dress minimum: apply_cap_fix_moves
        # backfills with cap-exempt league fillers, so the lineup
        # stays legal. Still bounded: never NMC, never injured/IR,
        # never fillers, never 82+ overall core/franchise pieces
        # (the locked-core invariant),
        # only enough bodies to cover. A genuinely locked roster
        # (all NMC/82+/injured) still fails closed below.
        if covered < over_amount:
            _final = []
            for p in roster:
                if id(p) in _chosen:
                    continue
                if bool(getattr(p, "is_injured", False)) \
                        or _on_any_ir(p) or _is_nmc(p) or _is_filler(p) \
                        or bool(getattr(p, "on_waivers", False)):
                    continue
                if _player_overall(p) > 81:
                    continue
                _shed = _shed_of(p)
                _bo = _buyout_savings(p, _hit(p))
                # Prefer assignment (no dead cap); buy out only
                # when it frees at least twice the assignment shed.
                if _bo > 2 * max(_shed, 0) and _bo > 0:
                    _kind, _gain = "buyout", _bo
                elif _shed > 0:
                    _kind, _gain = "waive_demote", _shed
                else:
                    continue
                _final.append((p, _kind, _gain))
            _final.sort(key=lambda t: (
                _trade_value(t[0]) / max(1.0, t[2] / 1e6),
                _trade_value(t[0])))
            for p, _kind, _gain in _final:
                if covered >= over_amount:
                    break
                moves.append((_kind, p, _gain))
                _chosen.add(id(p))
                covered += _gain

    if covered < over_amount:
        # Name the actual constraint so the report is actionable.
        try:
            _locked = sum(_hit(p) for p in risky)
        except Exception:
            _locked = 0
        try:
            _nmc_n = sum(1 for p in roster if _is_nmc(p))
        except Exception:
            _nmc_n = 0
        _inj = list(ltir_ineligible)
        parts = [f"Safe moves free ${covered:,.0f}, need "
                 f"${over_amount:,.0f}."]
        if _locked > 0:
            parts.append(
                f"${_locked:,.0f} is locked in valuable waiver-eligible "
                f"contracts the auto-fix will not risk on waivers.")
        if _nmc_n:
            parts.append(
                f"{_nmc_n} no-movement clause(s) can't be demoted "
                f"without consent.")
        if _inj:
            _reasons = "; ".join(
                f"{getattr(p, 'full_name', '?')}: {why or 'not eligible'}"
                for p, why in _inj[:3])
            parts.append(
                f"{len(_inj)} injured player(s) aren't LTIR-eligible "
                f"({_reasons}).")
        if dress_skipped:
            parts.append(
                f"{dress_skipped} otherwise-safe demotion(s) would break "
                f"the dressed 18+2 minimum.")
        if _pair_exhausted and (_demote_pair_cands or _recall_pool):
            # Step 3 ran but no (further) demote+recall paper transaction
            # covers the remainder -- say exactly why so the GM knows the
            # real gap.
            if not _demote_pair_cands:
                _pair_why = ("no waiver-safe demotion candidate with a "
                             "positive cap shed is available")
            elif not _recall_pool:
                _pair_why = ("no healthy, recall-eligible AHL player is "
                             "available to backfill the roster")
            else:
                _pair_why = ("no demote-and-recall pair covers the "
                             "remainder -- the cheapest healthy AHL callup "
                             "costs more than the safest demotion sheds, "
                             "or none plays the needed position")
            parts.append(f"Paper-transaction fix unavailable: {_pair_why}.")
        parts.append("Resolve manually (trade or buyout).")
        return moves, " ".join(parts)
    return moves, None


def apply_cap_fix_moves(team, moves, current_date=None, app=None):
    """Apply ('ltir'|'demote'|'release', player, predicted_relief) moves from
    auto_fix_salary_cap().

    LTIRs go through ir_system.place_on_ltir (eligibility + relief-pool
    bookkeeping -- never just flag-flipping); demotions move the player
    from team.roster to team.ahl_roster, the list the cap accounting
    actually reads. (team.farm_team does not exist anywhere in the
    codebase; the old apply code dropped demoted players out of the
    organization entirely.) Releases remove unsigned (expired-contract)
    players from the roster entirely -- they have no contract, so there
    is no buyout, no waiver, no penalty; they become free agents.
    Demote+recall pairs apply the recall FIRST (the roster never dips
    below the dressed 18+2 minimum mid-apply) and roll the recall back
    if the demote half fails, so no half-applied pair survives.

    ``app`` is the game manager: with it a demoted man who needs waivers
    goes on the wire, like any other.

    Returns (applied, skipped): applied = [(player, kind, relief)],
    skipped = [(player, reason)]. Never raises.
    """
    applied, skipped = [], []

    def _down(p):
        from roster_limits import _send_down
        if app is not None and p in team.roster:
            _send_down(app, team, p)
            return
        if p in team.roster:
            team.roster.remove(p)
        if p not in team.ahl_roster:
            team.ahl_roster.append(p)
    try:
        import ir_system as _irs
    except Exception:
        _irs = None
    try:
        from salary_cap_system import (_active_roster_hit as _arh,
                                       minor_league_cap_charge as _mlcc)
    except Exception:
        _arh = _mlcc = None
    # Releases first: unsigned players are the "phantom" overage -- clear
    # them before LTIR snapshots cap space.
    for kind, p, ch in (moves or []):
        if kind != 'release':
            continue
        try:
            # Use the game's canonical remove_player: sets team_name to
            # "Free Agent" (so they appear in the FA pool), records
            # last_team_name (loyalty model), and closes the stint history.
            # Raw roster.remove() would orphan them -- invisible to free
            # agency, corrupting downstream systems.
            _remover = getattr(team, "remove_player", None)
            if callable(_remover):
                _remover(p)
            else:
                # Fallback for duck-typed team objects without remove_player
                _ros = getattr(team, 'roster', None)
                if _ros is not None and p in _ros:
                    _ros.remove(p)
                _ahl = getattr(team, 'ahl_roster', None)
                if _ahl is not None and p in _ahl:
                    _ahl.remove(p)
                try:
                    p.team_name = "Free Agent"
                except Exception:
                    pass
            applied.append((p, kind, ch))
        except Exception as e:
            skipped.append((p, f"release failed: {e}"))
    # LTIR placement: place_on_ltir snapshots cap space at placement.
    # Releases (Step 0) run first so the phantom overage clears before the
    # snapshot; in the over-cap regime space is 0 either way, so the
    # planner's prediction (full hit) matches. LTIRs run before demotions
    # for the same snapshot reason.
    for kind, p, ch in (moves or []):
        if kind != 'ltir':
            continue
        try:
            if _irs is None:
                raise RuntimeError("ir_system unavailable")
            ok, why = _irs.place_on_ltir(team, p, current_date)
        except Exception as e:
            ok, why = False, str(e) or "LTIR placement failed"
        if ok:
            applied.append((p, kind, ch))
        else:
            skipped.append((p, f"LTIR refused: {why}"))
    # Demote+recall paper transactions: recall FIRST so the roster never
    # dips below the dressed 18+2 minimum mid-apply (demote-first would
    # momentarily break it). Applied as two entries -- (q, 'recall',
    # -net_add) then (p, 'demote', shed) -- so their relief sums to the
    # predicted net and every caller formatting (player, kind, relief)
    # tuples keeps working unchanged. If the demote half fails, the
    # recall is rolled back: a half-applied pair would make the cap
    # WORSE, never better.
    for kind, p, ch in (moves or []):
        if kind != 'demote_recall':
            continue
        try:
            _p, _q = p
        except Exception:
            skipped.append((p, "demote_recall malformed (not a pair)"))
            continue
        try:
            _ros = getattr(team, 'roster', None)
            _ahl = getattr(team, 'ahl_roster', None)
            if _ahl is None or _ros is None or _arh is None:
                raise RuntimeError("no ahl_roster/roster/cap accounting "
                                   "for paper transaction")
            # Price it first: a failure here must not leave him moved.
            _add = (int(_arh(_q) or 0) - int(_mlcc(_q) or 0))
            if _q in _ahl:
                _ahl.remove(_q)
            if _q not in _ros:
                _ros.append(_q)
            applied.append((_q, 'recall', -_add))
        except Exception as e:
            skipped.append((_q, f"recall failed: {e}"))
            continue
        try:
            _shed = max(0, int(_arh(_p) or 0) - int(_mlcc(_p) or 0))
            _down(_p)
            applied.append((_p, 'demote', _shed))
        except Exception as e:
            # Roll back the recall: leave no half-applied pair behind.
            try:
                if _q in _ros:
                    _ros.remove(_q)
                if _q not in _ahl:
                    _ahl.append(_q)
            except Exception:
                pass
            _rb = [a for a in applied if a[0] is _q and a[1] == 'recall']
            for _r in _rb:
                applied.remove(_r)
            skipped.append((_p, f"demote failed: {e} (recall rolled back)"))
    for kind, p, ch in (moves or []):
        if kind not in ('demote', 'waive_demote'):
            continue
        try:
            if getattr(team, 'ahl_roster', None) is None:
                raise RuntimeError("no ahl_roster to receive demotion")
            if kind == 'waive_demote':
                # Waive-and-assign of healed-IR depth: assignment ends
                # the IR stash (he was activated to be movable).
                try:
                    p.ir_status = "None"
                    p.ir_placed_date = ""
                    p.on_waivers = False
                    p.waiver_days = 0
                except Exception:
                    pass
            _down(p)
            applied.append((p, kind, ch))
        except Exception as e:
            skipped.append((p, f"demote failed: {e}"))
    # Buyouts (escalation): execute_buyout writes the dead-cap schedule
    # and frees the player; it only removes him from team.roster, so
    # clear the AHL/prospect lists here too (buried buyouts live there).
    for kind, p, ch in (moves or []):
        if kind != 'buyout':
            continue
        try:
            import buyout_window as _bw
            _sy = int(getattr(team, "_cap_season_year", 0) or 0)
            if _sy and getattr(current_date, "month", 0) == 6:
                _sy += 1            # the dead cap starts next season
            if not _sy:
                _d = current_date
                if _d is not None and hasattr(_d, "year"):
                    _sy = _d.year if _d.month >= 6 else _d.year - 1
                else:
                    _sy = 2026
            _tot, _ann, _yrs, _rows = _bw.execute_buyout(
                None, team, p, season_year=_sy, today=current_date)
            if not _rows:
                raise RuntimeError("buyout schedule empty")
            for _attr in ("roster", "ahl_roster", "prospects"):
                _lst = getattr(team, _attr, None)
                if _lst is not None and p in _lst:
                    _lst.remove(p)
            try:
                p.ir_status = "None"
                p.ir_placed_date = ""
                p.on_waivers = False
                p.waiver_days = 0
            except Exception:
                pass
            applied.append((p, kind, ch))
        except Exception as e:
            skipped.append((p, f"buyout failed: {e}"))
    # Lineup-slot hygiene: any shed (demote/release/buyout) can leave a
    # stored slot holding a now-unavailable/off-roster player (seed202:
    # F2_LW Logan Reyes after assignment). Scrub immediately so the
    # next game/invariant check dresses a legal slot, not a ghost.
    if applied:
        try:
            from roster_limits import scrub_team_lineup
            scrub_team_lineup(team)
        except Exception:
            pass
        # Step-4f final escalation may shed below the dressed 18+2
        # minimum (that is its point -- the alternative is a
        # permanent LTIR/cap softlock). Backfill with cap-exempt
        # league fillers ONLY: ensure_legal_lineup's recall cascade
        # prices headroom against cap+LTIR relief, so it recalls
        # the just-demoted contracts straight back and undoes the
        # activation shed (verified on the seed1717 shape). Filler
        # summon is exact-shortfall and cap-exempt by construction.
        # No-op when already dressable.
        try:
            from roster_limits import summon_emergency_fillers
            summon_emergency_fillers(team)
            scrub_team_lineup(team)
        except Exception:
            pass
    return applied, skipped
