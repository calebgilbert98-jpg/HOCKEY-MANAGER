"""NHL roster limits, dressed minimums, rights lifecycle, emergency fillers.

True-NHL rules (Chris's rulings, 2026-10-01):
  - 23-man active roster max: day gate, user AND AI.
  - 50 standard-player-contract limit: day gate + AI prevention.
  - No NHL roster minimum: enforced at the dressed lineup instead --
    18 skaters + 2 goalies must be available (not injured, not
    season-ineligible). Outbound moves that would break the ability to
    dress a lineup are blocked.
  - Over-cap/under-minimum deadlock: emergency fillers -- league-minimum,
    replacement-level (<=65 by construction) players auto-summoned even
    over the cap (the league exception), exempt from the 23-man count and
    cap-exempt at the day gate, clearly marked, user+AI identical,
    auto-released when unneeded. The dressed-lineup day gate is
    Eastside-style auto: shortfalls summon fill-ins with an FYI note,
    never a hard blocker (the 23-man and 50-contract gates stay hard).
  - Rights: RFA rights retained indefinitely (never relinquished);
    qualified-but-unsigned RFA past Dec 1 is ineligible for the rest of
    that season; unsigned UFAs (expired contracts) leave the roster AND the
    cap at the July pass (the structural fix for Sim A's $31.36M phantom
    overage). Drafted-prospect rights use the existing
    _rollover_draft_rights windows.

All helpers are defensive (getattr-based) so old saves and odd states
fail soft, never crash. Additive: nothing here edits Caleb's systems, it
only reads them.
"""

import importlib  # R18 deferred Tk-module imports
import random

# --- Limits -----------------------------------------------------------------
ACTIVE_ROSTER_MAX = 23          # NHL 23-man active roster
#: Coach-upgrade threshold: a healthy scratch (goalie or skater) draws
#: back in over the worst dressed player in his group only when he
#: out-rates him by at least this many OVR. Surfaced on the Lines
#: screen so the rule is visible, not a hidden scrub behaviour.
COACH_UPGRADE_OVR_GAP = 2
SPC_LIMIT = 50                # NHL 50 standard player contracts
DRESSED_SKATERS_MIN = 18      # NHL dressed lineup: 18 skaters...
DRESSED_GOALIES_MIN = 2       # ...and 2 goalies
EMERGENCY_OVERALL_CAP = 65    # fillers are replacement-level+, never more
                             # (Chris's Part 3 spec: decent, not scrub-useless)
DEC1_MONTH, DEC1_DAY = 12, 1  # RFA ineligibility date (real NHL: Dec 1)


# --- Predicates --------------------------------------------------------------
def _human_managed(team) -> bool:
    """PD-12/13: True for clubs a person runs (host user or MP-claimed).
    AI compliance/market passes must skip them; bulk/auto user club is
    AI-run and returns False (game_classes.is_human_managed)."""
    try:
        from game_classes import is_human_managed
        return bool(is_human_managed(team))
    except Exception:
        return bool(getattr(team, "is_user_team", False)
                    or getattr(team, "is_human_managed", False))


def is_emergency_filler(p) -> bool:
    # Pass8 laneC perf: direct attr; AttributeError (missing field,
    # the getattr default case) coalesces to False, any other
    # exception propagates exactly as getattr would.
    try:
        return bool(p.emergency_filler)
    except AttributeError:
        return False


_SKATER_CODES = frozenset(("C", "LW", "RW", "LD", "RD"))


def _is_goalie(p) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


def has_active_contract(p) -> bool:
    """True NHL: only players under contract count as roster/SPC members.
    Unsigned players (expired deals, rights retained) are attached to the
    club but occupy no roster or contract slot."""
    try:
        try:
            c = p.contract
        except AttributeError:
            return False
        if c is None:
            return False
        yrs = getattr(c, "years_remaining", 0)
        # Pass9 laneC perf: int fast path (bool/float/str keep the
        # int(yrs or 0) conversion exactly).
        if type(yrs) is int:
            return yrs > 0
        return int(yrs or 0) > 0
    except Exception:
        return False


def is_available(p) -> bool:
    """Can dress tonight: under contract, not injured, not Dec-1 ineligible,
    not stashed on IR/LTIR (ir_system.py -- a healed player blocked from
    activation by the 7-day minimum or LTIR cap room stays on IR and
    cannot dress)."""
    try:
        try:
            c = p.contract
        except AttributeError:
            return False
        if c is None:
            return False
        yrs = getattr(c, "years_remaining", 0)
        if type(yrs) is int:
            if yrs <= 0:
                return False
        elif int(yrs or 0) <= 0:
            return False
        # Pass8 laneC perf: direct attrs; AttributeError coalesces
        # to the getattr default exactly, other exceptions land in
        # the outer except as before.
        try:
            if bool(p.is_injured):
                return False
        except AttributeError:
            pass
        try:
            if bool(p.season_ineligible):
                return False
        except AttributeError:
            pass
        try:
            ir = p.ir_status
        except AttributeError:
            ir = "None"
        if str(ir or "None") in ("IR", "LTIR"):
            return False
        # On the waiver wire he is in transit to the AHL (assignment
        # pending claim/clearance): he cannot dress and must not be
        # recalled/promoted back the next day, or the wire churn that
        # inflated raw cap totals (2026-12-29 audit) restarts.
        if bool(getattr(p, "on_waivers", False)):
            return False
        return True
    except Exception:
        return False


# --- Counts ------------------------------------------------------------------
def _unique_players(players):
    """De-dupe by identity: a player listed twice (roster+farm, or
    twice on one list -- corrupted states other bugs have produced)
    is one body, not two, for every count below."""
    # Pass8 laneC perf: dict comp is the identical identity dedupe
    # (first-occurrence order; a duplicate id() is the same live
    # object, so the overwritten value is that object) in C-speed
    # loop form. Microbench -60% at 50 players.
    return list({id(p): p for p in players or []}.values())


def _all_players(team):
    try:
        return _unique_players(
            list(getattr(team, "roster", None) or [])
            + list(getattr(team, "ahl_roster", None) or [])
            + list(getattr(team, "prospects", None) or []))
    except Exception:
        return []


def active_max(team) -> int:
    """How many a club may carry: 23 in the NHL, more where the league
    has no farm system."""
    from managed_leagues import SQUAD_MAX, is_managed
    return SQUAD_MAX if is_managed(getattr(team, "league_name", "")) \
        else ACTIVE_ROSTER_MAX


def active_roster_count(team) -> int:
    """NHL 23-man count: active contracts on the NHL roster, emergency
    fillers exempt (NHL emergency-recall exemption). Players currently on
    the waiver wire are excluded -- they're in transit off the roster and
    the 2-day clock ticks in daily maintenance; counting them softlocked
    the day advance (blocker armed, clock never ticked). IR/LTIR players
    are excluded -- they don't count against the 23-man limit (real NHL;
    ir_system.py)."""
    # Pass9 laneC perf: fused loop, predicates inlined in the same
    # short-circuit order with the same exception destinations
    # (has_active_contract errors skip the player; emergency_filler /
    # on_waivers / ir_status non-AttributeErrors abort to 0, exactly
    # as the genexpr form did). Microbench -27% (qa_struct9_laneC).
    try:
        n = 0
        for p in _unique_players(getattr(team, "roster", None) or []):
            try:
                try:
                    c = p.contract
                except AttributeError:
                    continue
                if c is None:
                    continue
                yrs = getattr(c, "years_remaining", 0)
                if type(yrs) is int:
                    if yrs <= 0:
                        continue
                elif int(yrs or 0) <= 0:
                    continue
            except Exception:
                continue
            try:
                if p.emergency_filler:
                    continue
            except AttributeError:
                pass
            if getattr(p, "on_waivers", False):
                continue
            if str(getattr(p, "ir_status", "None") or "None") \
                    in ("IR", "LTIR"):
                continue
            n += 1
        return n
    except Exception:
        return 0


def spc_count(team) -> int:
    """Standard player contracts across the organization (fillers exempt --
    the league exception)."""
    # Pass9 laneC perf: fused, same contract as active_roster_count.
    try:
        n = 0
        for p in _all_players(team):
            try:
                try:
                    c = p.contract
                except AttributeError:
                    continue
                if c is None:
                    continue
                yrs = getattr(c, "years_remaining", 0)
                if type(yrs) is int:
                    if yrs <= 0:
                        continue
                elif int(yrs or 0) <= 0:
                    continue
            except Exception:
                continue
            try:
                if p.emergency_filler:
                    continue
            except AttributeError:
                pass
            n += 1
        return n
    except Exception:
        return 0


def dressable_skaters(team) -> int:
    try:
        return _dressable_counts(team)[0]
    except Exception:
        return 0


def dressable_goalies(team) -> int:
    try:
        return _dressable_counts(team)[1]
    except Exception:
        return 0


def _dressable_counts(team, cap=False):
    """(skaters, goalies) dressable, one roster pass. cap=True stops
    once both minimums are met (can_dress_lineup only)."""
    # Pass9 laneC perf: is_available/_is_goalie inlined, same order
    # and exception destinations (availability errors skip the
    # player; goalie-test errors count him as a skater).
    sk = go = 0
    for p in _unique_players(getattr(team, "roster", None) or []):
        try:
            try:
                c = p.contract
            except AttributeError:
                continue
            if c is None:
                continue
            yrs = getattr(c, "years_remaining", 0)
            if type(yrs) is int:
                if yrs <= 0:
                    continue
            elif int(yrs or 0) <= 0:
                continue
            try:
                if p.is_injured:
                    continue
            except AttributeError:
                pass
            try:
                if p.season_ineligible:
                    continue
            except AttributeError:
                pass
            try:
                ir = p.ir_status
            except AttributeError:
                ir = "None"
            if str(ir or "None") in ("IR", "LTIR"):
                continue
            # Waiver wire: in transit to the AHL, cannot dress
            # (is_available / _lineup_available / active count all
            # exclude him). Counting wire bodies here made
            # can_dress_lineup/lineup_shortfall claim a club legal
            # while scrub could not dress them, so ensure_legal
            # under-summoned fillers/recalls and the club went
            # dress-short the day the wire cleared (v92 seed30
            # rollover: 8 dress_short_uncoverable).
            if bool(getattr(p, "on_waivers", False)):
                continue
        except Exception:
            continue
        try:
            v = getattr(getattr(p, "primary_position", None), "value", None)
            goalie = v not in _SKATER_CODES and _is_goalie(p)
        except Exception:
            goalie = False
        if goalie:
            go += 1
        else:
            sk += 1
        if cap and sk >= DRESSED_SKATERS_MIN and go >= DRESSED_GOALIES_MIN:
            break
    return sk, go


def can_dress_lineup(team) -> bool:
    try:
        sk, go = _dressable_counts(team, cap=True)
    except Exception:
        return False
    return sk >= DRESSED_SKATERS_MIN and go >= DRESSED_GOALIES_MIN


def lineup_shortfall(team):
    """(skaters_needed, goalies_needed) to dress a legal lineup."""
    try:
        sk, go = _dressable_counts(team)
        return (max(0, DRESSED_SKATERS_MIN - sk),
                max(0, DRESSED_GOALIES_MIN - go))
    except Exception:
        return (0, 0)


def would_break_dress_minimum(team, outgoing, incoming=None) -> bool:
    """True if removing `outgoing` players leaves the club unable to dress
    18+2. `incoming` (trade acquisitions) counts toward the post-deal
    lineup, so a 1-for-1 swap at exactly 18+2 stays legal (UI-BUG-04).
    Used to guard demotions, waiver placements, and trades."""
    try:
        out_ids = {id(p) for p in (outgoing or [])}
        roster = _unique_players(getattr(team, "roster", None) or [])
        roster_ids = {id(p) for p in roster}
        # Pass9 laneC perf: one pass instead of two (same counts;
        # plain-attr players, exception destination unchanged).
        sk = go = 0
        for p in roster:
            if not is_available(p) or id(p) in out_ids:
                continue
            if _is_goalie(p):
                go += 1
            else:
                sk += 1
        # Incoming trade acquisitions dress for their new club (UI-BUG-04).
        # The same body listed twice, or already rostered and not
        # outgoing, is still one body.
        for p in _unique_players(incoming or []):
            # Already counted above if available on roster and staying.
            if id(p) in roster_ids and id(p) not in out_ids and is_available(p):
                continue
            # Pending activations (healed LTIR) count: only injury
            # disqualifies, not the IR/LTIR stash flag.
            if bool(getattr(p, "is_injured", False)):
                continue
            if bool(getattr(p, "season_ineligible", False)):
                continue
            if _is_goalie(p):
                go += 1
            else:
                sk += 1
        return sk < DRESSED_SKATERS_MIN or go < DRESSED_GOALIES_MIN
    except Exception:
        return True  # a lineup nobody can count is not safe to cut


def emergency_filler_charge(team) -> int:
    """Total cap charge of emergency fillers -- excluded from the day-gate
    compliance check (the league exception: summonable even over the cap)."""
    try:
        total = 0
        for p in (getattr(team, "roster", None) or []):
            if not is_emergency_filler(p):
                continue
            c = getattr(p, "contract", None)
            total += int(getattr(c, "salary", 0) or 0)
        return max(0, total)
    except Exception:
        return 0


# --- Signing guard -----------------------------------------------------------
def can_sign_player(player):
    """(ok, reason). Dec-1 ineligible RFAs can't sign anywhere; emergency
    fillers can't be extended or re-signed (they're summoned, not signed)."""
    try:
        if bool(getattr(player, "season_ineligible", False)):
            return (False, "He's ineligible to sign -- an unsigned RFA past "
                           "the December 1 deadline can't play this season "
                           "(rights retained).")
        if is_emergency_filler(player):
            return (False, "Emergency fill-ins can't be signed to standard "
                           "deals -- they're league-exception recalls, not "
                           "roster players.")
        return (True, "")
    except Exception:
        return (True, "")


def live_ufa_consideration_ids(league):
    """Player ids with a LIVE UFA consideration (open window, at least
    one bid on the table). Instant-signing paths (emergency / floor /
    depth / BPA / crease) must refuse these players: signing one out
    from under an open bidding window preempts every bidder -- above
    all the human GM, whose Jul 1 offer would silently lose to a
    compliance backstop. The consideration tick resolves them.
    Never raises; empty set when no window is open."""
    out = set()
    try:
        cons = getattr(league, "ufa_considerations", None)
        if isinstance(cons, dict):
            for pid, row in cons.items():
                if isinstance(row, dict) \
                        and row.get("stage") == "open" \
                        and row.get("offers"):
                    out.add(pid)
    except Exception:
        pass
    return out


def has_live_ufa_consideration(league, player) -> bool:
    try:
        return getattr(player, "id", None) in \
            live_ufa_consideration_ids(league)
    except Exception:
        return False


def remove_player_identity(lst, player) -> bool:
    """Remove `player` from `lst` by identity (id-attribute fallback).

    `lst.remove(player)` / `player in lst` pay a Player.__eq__ call
    per element; on the ~1,200-man FA pool inside per-signing loops
    that was millions of eq calls per rollover. The exact object is
    what every signing/claim path means to move; the id fallback
    preserves the old eq-by-id result when a same-id twin is listed
    instead. Returns True when an element was removed."""
    try:
        for i, p in enumerate(lst):
            if p is player:
                del lst[i]
                return True
        pid = getattr(player, "id", None)
        if pid is not None:
            for i, p in enumerate(lst):
                if getattr(p, "id", None) == pid:
                    del lst[i]
                    return True
    except Exception:
        pass
    return False


def contains_player_identity(lst, player) -> bool:
    """Identity/id membership without Player.__eq__ scans (see
    remove_player_identity)."""
    try:
        pid = getattr(player, "id", None)
        for p in lst or []:
            if p is player:
                return True
            if pid is not None and getattr(p, "id", None) == pid:
                return True
    except Exception:
        pass
    return False


# --- Day gates (user) ----------------------------------------------------------
def _mail(app, team, msg):
    """Into the club's inbox (the user's club when none is named)."""
    gm = app if hasattr(app, "send_email_to_team") else getattr(
        app, "game_manager", None)
    gm.send_email_to_team(team or getattr(app, "user_team", None), msg)


def _warn_spc_over_limit(app, team, s):
    """Soft FYI when over the 50-contract NHL limit (Chris's call 2026-10-02:
    the only HARD pre-game gates are cap compliance + the 23-man active
    roster; the 50 SPC total is advisory). News_log + inbox, once per day.
    Never raises, never blocks."""
    try:
        date = _current_date(app)
        if getattr(team, "_spc_warn_date", None) == date:
            return
        team._spc_warn_date = date
        story = (f"Roster note: {s} standard player contracts on the books "
                 f"-- over the NHL's 50-contract limit. Not a blocker, but "
                 f"the league office frowns on it: move contracts out when "
                 f"you get a chance.")
        try:
            log = getattr(app, "news_log", None)
            if isinstance(log, list):
                log.append({"date": date, "story": f"📋 {story}"})
        except Exception:
            pass
        try:
            from game_classes import EmailMessage
            msg = EmailMessage(
                sender="League Office",
                sender_type="System",
                subject="Over the 50-contract limit",
                content=(story + "\n\nThis won't stop you playing -- only "
                         "the salary cap and the 23-man active roster are "
                         "hard gates before a game. But a big contract "
                         "ledger ties up flexibility."),
                category="Roster",
                is_important=False,
                requires_response=False,
                action_type="spc_over_limit_notice",
            )
            _mail(app, team, msg)
        except Exception:
            pass
    except Exception:
        pass


def auto_recall_enabled(app) -> bool:
    """Auto-recall on dress shortage (default ON).

    The deep playtest's top friction was the daily dress_minimum modal
    ("still short sk=1 after IR+recalls" x26) even when the AHL club
    could legally cover: the GM had to click through a blocker to pick
    the obvious recall. Now the emergency cascade runs immediately and
    reports by news/inbox FYI; the picker blocker only appears when
    the user opts out (settings gameplay.auto_recall_on_shortage =
    False, or app.auto_recall_on_shortage = False) or the cascade
    still cannot dress a lineup. Never on an MP client (host owns
    roster state)."""
    try:
        if callable(getattr(app, "_mp_client_mode", None)) \
                and app._mp_client_mode():
            return False
    except Exception:
        pass
    v = getattr(app, "auto_recall_on_shortage", None)
    if v is not None:
        return bool(v)
    try:
        s = app.get_settings() or {}
        return bool((s.get("gameplay") or {}).get(
            "auto_recall_on_shortage", True))
    except Exception:
        return True


def _send_down(app, team, player) -> bool:
    """The GM sends a man to the farm. True when he went straight down,
    False when he needs waivers and is on the wire now."""
    from waiver_logic import _place_on_wire, _wire, is_waiver_eligible
    league = getattr(app, "league", None)
    if is_waiver_eligible(player):
        _place_on_wire(league, app, _wire(league, app), team, player,
                       "assignment to the AHL")
        return False
    remove_player_identity(team.roster, player)
    if not contains_player_identity(team.ahl_roster, player):
        team.ahl_roster.append(player)
    import ahl_system
    ahl_system.stamp_ahl_assignment(player)
    return True


def camp_rosters_open(today) -> bool:
    """September is for camp: clubs carry more than 23 men until the
    October cuts."""
    return getattr(today, "month", 0) == 9


def roster_limit_blockers(app):
    """Blocker dicts in the get_continue_state shape. Hard pre-game gates
    (Chris's call 2026-10-02): the 23-man active max and the dressed-lineup
    minimum (with a summon-fillers action). The 50-contract total is
    advisory only -- a daily FYI, never a blocker."""
    blockers = []
    try:
        team = getattr(app, "user_team", None)
        if team is None:
            return blockers
        n = active_roster_count(team)
        if camp_rosters_open(_current_date(app)):
            n = min(n, active_max(team))
        if n > active_max(team):
            # Host ruling exemption (host_rulings.py): stands down
            # only on an explicit unexpired host decision.
            try:
                import host_rulings as _hr_rl
                if _hr_rl.ruling_active(
                        getattr(app, "league", None),
                        getattr(team, "team_name", ""), "roster",
                        _current_date(app)):
                    n = active_max(team)
            except Exception:
                pass
        if n > active_max(team):
            # Eastside-style quick fixes: IR-eligible injured players can
            # be stashed in one click; the rest need manual demotion.
            _ir_cands = ir_quick_fix_candidates(team)
            _ir_bit = ""
            _ir_action = None
            if _ir_cands:
                _names = ", ".join(
                    getattr(p, "full_name", "?") for p, _k in _ir_cands[:3])
                _ir_bit = (f" {len(_ir_cands)} injured player(s) can go "
                           f"straight to IR/LTIR ({_names}"
                           f"{'...' if len(_ir_cands) > 3 else ''}).")
                def _do_ir_fix(_t=team, _app=app):
                    try:
                        _n, _who = apply_ir_quick_fix(
                            _t, getattr(_app, "current_date", None))
                        if _n:
                            _app.add_news(
                                f"🏥 Placed {', '.join(_who)} on "
                                f"IR/LTIR ({n - _n} active).")
                    except Exception:
                        pass
                _ir_action = ('IR injured players', _do_ir_fix)
            def _auto_demote(_t=team, _app=app, _n=n):
                """Auto-resolve: demote waiver-safe players to get to 23."""
                try:
                    from auto_resolve import auto_fix_roster_limit
                    over_by = _n - active_max(team)
                    demoted, err = auto_fix_roster_limit(_t, over_by)
                    # S1-1: apply the partial demotion even when err is
                    # set -- discarding it left the blocker untouched.
                    _waived = [p for p in demoted
                               if not _send_down(_app, _t, p)]
                    _names = ", ".join(
                        getattr(p, 'full_name', '?') for p in demoted)
                    if demoted:
                        _app.add_news(
                            f"Auto-demoted {len(demoted)} player(s) to AHL "
                            f"({_names})."
                            + (f" {len(_waived)} of them had to go on "
                               f"waivers first: "
                               + ", ".join(getattr(p, 'full_name', '?')
                                           for p in _waived) + "."
                               if _waived else ""))
                    if err:
                        # Nobody else is safe to send down: the injured
                        # can still come off the active roster.
                        _stashed = apply_ir_quick_fix(
                            _t, getattr(_app, "current_date", None))[1]
                        if _stashed:
                            _app.add_news(
                                f"Placed {', '.join(_stashed)} on IR/LTIR.")
                        else:
                            _app.add_news(
                                f"Auto-demote partial: {err}")
                except Exception as e:
                    try:
                        _app.add_news(f"Auto-demote failed: {e}")
                    except Exception:
                        pass
            blockers.append({
                'id': 'roster_limit_23',
                'title': 'Active roster over the 23-man limit',
                'detail': (f"{n} players on the active roster -- the NHL "
                           f"limit is {active_max(team)} (emergency fill-ins "
                           f"don't count).{_ir_bit} Demote or waive players "
                           f"before advancing."),
                'action': ('Open Roster', getattr(app, 'open_roster_window',
                                                  lambda: None)),
                'secondary_action': _ir_action,
                'auto_action': ('Auto-demote (waiver-safe)', _auto_demote),
            })
        s = spc_count(team)
        if s > SPC_LIMIT:
            # Advisory only (Chris's call 2026-10-02): the 50-contract total
            # is not a hard gate -- only cap + 23-man block games. Warn once
            # per day; never block.
            _warn_spc_over_limit(app, team, s)
        _recall_blocker_added = False
        if not can_dress_lineup(team):
            sk_need, go_need = lineup_shortfall(team)
            # Read only: this runs on every look at the Continue button.
            # user_roster_compliance covers the hole in the daily pass;
            # what is left here is the GM's call, one click away.
            _coverable, cands = recall_coverage(team, sk_need, go_need)
            if _coverable and cands:
                _recall_blocker_added = True
                _need_bits = []
                if sk_need:
                    _need_bits.append(
                        f"{sk_need} skater{'s' if sk_need != 1 else ''}")
                if go_need:
                    _need_bits.append(
                        f"{go_need} goalie{'s' if go_need != 1 else ''}")
                _top = ", ".join(
                    f"{getattr(p, 'first_name', '?')} "
                    f"{getattr(p, 'last_name', '')} "
                    f"({_overall(p)})"
                    for p in cands[:3])
                def _auto_recall(_t=team, _app=app):
                    """Auto-resolve via the full emergency cascade --
                    guaranteed to leave a dressable lineup."""
                    try:
                        _rep = ensure_legal_lineup(
                            _t, league=getattr(_app, "league", None),
                            app=_app)
                        _notify_emergency_cover(_app, _t, _rep)
                    except Exception as e:
                        try:
                            _app.add_news(f"Auto-recall failed: {e}")
                        except Exception:
                            pass
                blockers.append({
                    'id': 'dress_minimum',
                    'title': "Can't dress a legal lineup",
                    'detail': (
                        f"Only {dressable_skaters(team)} skaters and "
                        f"{dressable_goalies(team)} goalies available "
                        f"({', '.join(_need_bits)} short). Your AHL club "
                        f"can cover it -- {_top}. Recall them instead of "
                        f"icing emergency fill-ins."),
                    'action': ('Review AHL recalls',
                               lambda: app.open_recall_picker()),
                    'auto_action': ('Auto-recall best available',
                                    _auto_recall),
                })
        def _auto_cascade_retry(_t=team, _app=app):
            """Delegate: re-run the emergency cascade; report honestly."""
            try:
                _rep = ensure_legal_lineup(
                    _t, league=getattr(_app, "league", None), app=_app)
                _notify_emergency_cover(_app, _t, _rep)
                return can_dress_lineup(_t)
            except Exception as e:
                try:
                    _app.add_news(f"Emergency cascade failed: {e}")
                except Exception:
                    pass
                return False
        if not can_dress_lineup(team) and not _recall_blocker_added:
            sk, go = lineup_shortfall(team)
            need = []
            if sk:
                need.append(f"{sk} skater{'s' if sk != 1 else ''}")
            if go:
                need.append(f"{go} goalie{'s' if go != 1 else ''}")
            blockers.append({
                'id': 'dress_minimum',
                'title': "Can't dress a legal lineup",
                'detail': (f"Only {dressable_skaters(team)} skaters and "
                           f"{dressable_goalies(team)} goalies available "
                           f"(18+2 needed), {', '.join(need)} short, and "
                           f"your AHL club can't cover it. Sign players, or "
                           f"let the staff find emergency help."),
                # Action route (2026-12-24): this still-short card used
                # to render with NO button at all. Signing is the fix,
                # so route to Free Agents (native maps free_agency).
                'action_id': 'free_agency',
                'action_label': 'Sign free agents',
                # Delegate lane: this variant had no auto_action, so no
                # Delegate option. Re-running the emergency cascade is
                # safe (it re-checks every step and reports); if the
                # club is still short the delegate report says so
                # plainly instead of pretending.
                'auto_action': ('Emergency cascade (recalls/signings)',
                                _auto_cascade_retry),
            })
    except Exception:
        pass
    return blockers


def ir_quick_fix_candidates(team):
    """Players eligible for IR right now (Eastside-style quick fix).

    Returns [(player, 'IR'|'LTIR')] for injured roster players who can
    be stashed to free 23-man spots. The game-day blocker offers this
    as a one-click action.
    """
    out = []
    try:
        import ir_system as _irs
        for p in (getattr(team, "roster", None) or []):
            try:
                if _irs.is_on_any_ir(p):
                    continue
                _ok_ltir, _ = _irs.eligible_for_ltir(p)
                if _ok_ltir:
                    out.append((p, "LTIR"))
                    continue
                _ok_ir, _ = _irs.eligible_for_ir(p)
                if _ok_ir:
                    out.append((p, "IR"))
            except Exception:
                continue
    except Exception:
        pass
    return out


def apply_ir_quick_fix(team, current_date=None):
    """Place all IR-eligible injured players on IR/LTIR (one click).

    Returns (placed_count, [names]). Eastside-style: clear the injured
    off the active roster so the club is game-day compliant.
    """
    placed = []
    try:
        import ir_system as _irs
        for p, kind in ir_quick_fix_candidates(team):
            try:
                if kind == "LTIR":
                    ok, _ = _irs.place_on_ltir(team, p, current_date)
                else:
                    ok, _ = _irs.place_on_ir(team, p, current_date)
                if ok:
                    placed.append(getattr(p, "full_name", "Player"))
            except Exception:
                continue
    except Exception:
        pass
    return len(placed), placed


# --- Emergency fillers ---------------------------------------------------------
# Chris's deadlock ruling: when a club can't dress 18+2 and can't afford
# (or fit under the cap for) a real signing, the league provides
# replacement-level emergency fill-ins -- the NHL emergency-recall idea.
# League-minimum salary, replacement-level+ overall (<=65 by
# construction), F/F potential, mid-career age (no prospect shine),
# clearly flagged, always assigned to the club (team back-pointer).
# They are summonable even over the cap and exempt from the 23-man/SPC counts and
# the day-gate cap check (the league exception). They cannot be traded,
# extended, waived, or developed, and they auto-release the moment the
# club can dress a lineup without them (plus a July sweep).

# Filler attribute band (Chris's Part 3 spec: replacement-level+, not
# scrub-useless, and not exploitable). overall_rating weights sum to
# 0.98-1.20 by position (Caleb's tuning -- protected ground, not
# touched), so 48-53 lands every filler at overall <= 63: decent enough
# to keep a short-handed club competitive, never a backdoor for cheap
# talent. Verified empirically in qa_roster_limits.
_FILLER_ATTR_MIN, _FILLER_ATTR_MAX = 48, 53

# Every attribute the overall formula reads (game_classes.Player.
# overall_rating). Clamping ALL of them pins the filler at ~55-60 with no
# backdoor for cheap talent via an unset high default.
_FILLER_ATTRS = (
    "skating", "shooting", "shooting_accuracy", "shooting_power", "passing",
    "passing_accuracy", "passing_creativity", "deking", "stickhandling",
    "vision", "hockey_iq", "offensive_awareness", "defensive_awareness",
    "checking", "faceoffs", "faceoff_wins", "strength", "balance",
    "aggressiveness", "bodycheck", "pokecheck", "shot_blocking",
    "stick_side", "screen_shots", "backhand", "wristshot", "slapshot",
    "one_timer", "loose_puck", "off_the_puck", "composure", "confidence",
    "focus", "determination", "endurance", "anticipation", "pressure_player",
    # goalie
    "goaltending", "reflexes", "positioning", "rebound_control",
    "puck_handling", "glove_hand", "breakaway_skill",
)


def _filler_name(rng):
    try:
        import database_generator as _dg
        nat = rng.choice(["Canada", "USA", "Sweden", "Finland", "Russia",
                          "Czech", "Other"])
        first = rng.choice(_dg.EXTENDED_FIRST_NAMES.get(nat) or ["Alex"])
        last = rng.choice(_dg.EXTENDED_LAST_NAMES.get(nat)
                          or _dg.EXTENDED_LAST_NAMES.get("Canada")
                          or ["Smith"])
        return f"{first} {last}", nat
    except Exception:
        return "Alex Smith", "Canada"


def _assign_filler_to_team(filler, team):
    """Attach a filler to a team so he always has a club back-pointer:
    prefer Team.add_player (sets team_name + opens a stint), fall back to
    a direct roster append + explicit team_name, then belt-and-braces
    verify team_name is set. Never raises. This is the fix for the
    None-team root cause behind the BUG-003/004/005 drop saga."""
    try:
        if filler is None or team is None:
            return
        roster = getattr(team, "roster", None)
        already = False
        try:
            already = roster is not None and filler in roster
        except Exception:
            pass
        if not already:
            try:
                team.add_player(filler)
            except Exception:
                try:
                    roster.append(filler)
                except Exception:
                    return
        try:
            if not getattr(filler, "team_name", None):
                filler.team_name = getattr(team, "team_name", None)
        except Exception:
            pass
    except Exception:
        pass


def make_emergency_filler(position, rng=None, team=None):
    """Build a replacement-level filler. Overall lands ~58-65 by
    construction; never a backdoor for cheap talent. When `team` is
    given, the filler is assigned to it (team back-pointer guaranteed)."""
    from game_classes import Player, PlayerPosition, Contract
    rng = rng or random  # career stream (rng_state.py)
    pos = position
    if isinstance(position, str):
        try:
            pos = PlayerPosition(position)
        except Exception:
            pos = PlayerPosition.CENTER
    name, nat = _filler_name(rng)
    try:
        _first, _last = name.split(" ", 1)
    except Exception:
        _first, _last = "Alex", "Smith"
    p = Player(_first, _last, age=rng.randint(26, 32),
               primary_position=pos)
    try:
        p.nationality = nat
    except Exception:
        pass
    for attr in _FILLER_ATTRS:
        try:
            setattr(p, attr, rng.randint(_FILLER_ATTR_MIN, _FILLER_ATTR_MAX))
        except Exception:
            pass
    try:
        p.potential_grade = "F"
        p.true_potential_grade = "F"
        p.emergency_filler = True
        p.injury_proneness = 5
    except Exception:
        pass
    try:
        p.contract = Contract(salary=_league_min_salary(),
                              years_remaining=1)
    except Exception:
        pass
    if team is not None:
        _assign_filler_to_team(p, team)
    return p


def summon_emergency_fillers(team, rng=None, sk_need=None, go_need=None):
    """Summon exactly the shortfall -- no stockpiling. Returns the list
    summoned. Safe to call when there's no shortfall (no-op).
    Explicit sk_need/go_need summon only the portion of a shortfall
    real recalls cannot cover (see recall_cover)."""
    summoned = []
    try:
        rng = rng or random  # career stream (rng_state.py)
        _sk, _go = lineup_shortfall(team)
        sk_need = _sk if sk_need is None else max(0, min(int(sk_need), _sk))
        go_need = _go if go_need is None else max(0, min(int(go_need), _go))
        if sk_need <= 0 and go_need <= 0:
            return summoned
        roster = getattr(team, "roster", None)
        if roster is None:
            return summoned
        from game_classes import PlayerPosition
        skate_positions = [PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
                           PlayerPosition.RIGHT_WING, PlayerPosition.LEFT_DEFENSE,
                           PlayerPosition.RIGHT_DEFENSE]
        for i in range(sk_need):
            filler = make_emergency_filler(skate_positions[i % len(skate_positions)], rng, team)
            _assign_filler_to_team(filler, team)
            summoned.append(filler)
        for _ in range(go_need):
            filler = make_emergency_filler(PlayerPosition.GOALIE, rng, team)
            _assign_filler_to_team(filler, team)
            summoned.append(filler)
    except Exception:
        pass
    return summoned


# --- AHL recalls ---------------------------------------------------------------
# Real-NHL behavior: when a club is short-handed (usually injuries), it
# recalls players from its own farm team BEFORE the league mints emergency
# exception players. Previously the compliance paths went straight to
# fillers, so every routine injury produced a fake player instead of a real
# recall -- and AHL prospects never got their NHL auditions. Recalls are
# real transactions: the player moves to the NHL roster, his salary counts
# against the cap, and the dressing-room/audition machinery fires exactly
# as it does for a user-initiated call-up (user/AI symmetric).


def _recall_block_reason(p):
    """None if this AHL player can be recalled, else a human reason."""
    try:
        import ahl_system as _ahl
        return _ahl.ahl_recall_block_reason(p)
    except Exception:
        return None


def _player_nhl_salary(p) -> int:
    """Cap hit (AAV: salary + signing bonus - retained, expired = 0).
    Name kept for callers; pricing recalls/promotions/claims at bare
    salary understated the gate charge by the bonus."""
    try:
        from salary_cap_system import player_aav
        return int(player_aav(p) or 0)
    except Exception:
        try:
            c = getattr(p, "contract", None)
            return int(getattr(c, "salary", 0) or 0)
        except Exception:
            return 0


def _career_date():
    """The running career's date, or None when no career is loaded."""
    try:
        import reputation_system as _rep
        return _rep._now() if _rep._now_provider is not None else None
    except Exception:
        return None


def _cap_headroom(team, current_date=None):
    """Dollars of cap room at the day gate, or None when the cap
    infrastructure can't answer (callers then refuse the move). Honors
    LTIR relief and the summer allowance on the game date."""
    try:
        if current_date is None:
            current_date = _career_date()
        from salary_cap_system import compliance_charge
        current = int(compliance_charge(team) or 0)
        # Emergency fillers are cap-exempt at the gate; don't let their
        # charge eat the headroom a real recall could use.
        current -= emergency_filler_charge(team)
        cap = 0
        try:
            from salary_cap_system import effective_ceiling as _eff
            cap = int(_eff(team, current_date) or 0)
        except Exception:
            pass
        if cap <= 0:
            try:
                import ir_system as _irs
                cap = int(_irs.effective_cap_ceiling(team) or 0)
            except Exception:
                pass
        if cap <= 0:
            try:
                from salary_cap_system import cap_breakdown
                bd = cap_breakdown(team)
                cap = int((bd or {}).get("cap", 0) or 0)
            except Exception:
                pass
        if cap <= 0:
            return None
        return cap - current
    except Exception:
        return None


def recall_fits_cap(team, player, extra_salary=0) -> bool:
    """Best-effort: would recalling this player keep the club cap-compliant?
    Honors LTIR relief (ir_system.effective_cap_ceiling). Fillers are
    cap-exempt, so a recall that breaks the cap is skipped and the
    shortfall falls through to fillers. An unknown cap refuses the recall.
    `extra_salary` accounts for recalls already queued in the same move."""
    try:
        headroom = _cap_headroom(team)
        if headroom is None:
            return False  # fail closed; fillers cover the dress hole
        # Incremental gate cost of the recall: he already counts his
        # buried charge in the minors, so only AAV - buried is new.
        incremental = _player_nhl_salary(player) - _buried_charge(player)
        return incremental + int(extra_salary or 0) <= headroom
    except Exception:
        return False


_recall_fits_cap = recall_fits_cap


def _overall(p) -> int:
    try:
        return int(p.overall_rating() or 0)
    except Exception:
        return 0


#: The most a player's situation can add to or take off his overall when
#: a club picks who to call up. Talent still decides most of them.
CALLUP_SWING = 3.0


def callup_case(player, team) -> float:
    """How strong his case is right now, on the overall scale.

    The same kid in the same injury crisis gets a different number
    depending on his head (confidence, composure), his coach, the hole
    he would fill, and his week on the farm."""
    from ahl_system import farm_heat
    from prospect_development import callup_readiness, situational_readiness
    moment = (situational_readiness(player, team)[0]
              - callup_readiness(player)) / 5.0  # 5 points per overall
    return _overall(player) + max(-CALLUP_SWING, min(
        CALLUP_SWING, moment + farm_heat(player)))


def callup_reason(player, team) -> str:
    """The one thing moving his case most right now, for the recall list.
    "" when he is simply judged on his overall."""
    from ahl_system import farm_heat
    from prospect_development import situational_readiness
    heat = farm_heat(player)
    legs = [(label, points / 5.0) for label, points
            in situational_readiness(player, team)[1]]
    legs.append(("Forcing the issue on the farm" if heat > 0
                 else "Struggling on the farm", heat))
    label, points = max(legs, key=lambda leg: abs(leg[1]))
    return f"{label} ({points:+.1f})" if abs(points) >= 0.5 else ""


def recall_candidates(team, need_skaters=0, need_goalies=0):
    """Best-first list of AHL players legally recallable right now to cover
    a dressed-lineup shortfall. Sorted: goalies first when goalies are
    needed, then by call-up case (see callup_case), preferring two-way deals
    (no waiver exposure on re-demotion -- the real NHL recall order).
    Never raises; returns [] when no one is eligible."""
    try:
        ahl = _unique_players(getattr(team, "ahl_roster", None) or [])
    except Exception:
        return []
    cands = []
    for p in ahl:
        try:
            if not is_available(p):
                continue
            if is_emergency_filler(p):
                continue
            if _recall_block_reason(p):
                continue
            cands.append(p)
        except Exception:
            continue
    def _two_way(p):
        try:
            return 1 if bool(getattr(getattr(p, "contract", None),
                                     "two_way", False)) else 0
        except Exception:
            return 0
    def _sort_key(p):
        goalie_first = 0 if (_is_goalie(p) and need_goalies > 0) else 1
        skater_first = 0 if (not _is_goalie(p) and need_skaters > 0) else 1
        # Best available for the need first; two-way deals break ties
        # (no waiver exposure on re-demotion -- the real NHL recall order).
        return (goalie_first, skater_first, -callup_case(p, team),
                -_two_way(p))
    cands.sort(key=_sort_key)
    return cands


def _stamp_recall_effects(team, player):
    """Ecosystem effects of a recall, mirroring app.call_up_to_nhl:
    audition baseline + dressing-room arrival cascade. Guarded; never raises."""
    try:
        player.nhl_audition = {
            "goals": getattr(player, "goals", 0) or 0,
            "assists": getattr(player, "assists", 0) or 0,
            "games_played": getattr(player, "games_played", 0) or 0,
        }
    except Exception:
        try:
            player.nhl_audition = None
        except Exception:
            pass
    try:
        _dr = importlib.import_module("dressing_room")
        _dr.cascade_on_arrival(team, player, how="callup", date_str="")
    except Exception:
        pass


def recall_best_available(team, need_skaters=0, need_goalies=0, rng=None):
    """Recall real AHL players to cover a dressed-lineup shortfall.
    Fills goalies first, then skaters, skipping anyone who fails the cap
    check (fillers are the cap-exempt fallback). Returns the recalled
    players. Never raises."""
    recalled = []
    try:
        if need_skaters <= 0 and need_goalies <= 0:
            return recalled
        roster = getattr(team, "roster", None)
        ahl = getattr(team, "ahl_roster", None)
        if roster is None or ahl is None:
            return recalled
        go_need, sk_need = int(need_goalies or 0), int(need_skaters or 0)
        for p in recall_candidates(team, sk_need, go_need):
            if go_need <= 0 and sk_need <= 0:
                break
            try:
                want_goalie = _is_goalie(p)
                if want_goalie and go_need <= 0:
                    continue
                if not want_goalie and sk_need <= 0:
                    continue
                if not _recall_fits_cap(team, p):
                    continue
                remove_player_identity(ahl, p)
                if not contains_player_identity(roster, p):
                    roster.append(p)
                # beta13 laneB: direct-append recall bypassed
                # Team.add_player, so no season-history stint anchor
                # opened and the player's GP sealed as zero at EOS.
                try:
                    from game_classes import open_stint, _team_abbr_safe
                    open_stint(p, _team_abbr_safe(
                        getattr(team, "team_name", "")))
                except Exception:
                    pass
                _stamp_recall_effects(team, p)
                recalled.append(p)
                if want_goalie:
                    go_need -= 1
                else:
                    sk_need -= 1
            except Exception:
                continue
    except Exception:
        pass
    return recalled


def _slots_free(team) -> int:
    """Open spots under the 23-man active limit (fillers/IR exempt)."""
    try:
        return max(0, active_max(team) - active_roster_count(team))
    except Exception:
        return active_max(team)


def _surplus_demotion_candidates(team, need_skaters=0, need_goalies=0):
    """Dressed surplus occupying 23-man slots/cap while the other
    position is short (e.g. 3 goalies dressed, 16 skaters: the 3rd
    goalie blocks the skater recall slot). Real clubs paper-demote
    the surplus body. Only men who need no waivers, two-way first, then
    cheapest; NMC and emergency fillers never. Returns demotion-order list."""
    try:
        roster = _unique_players(getattr(team, "roster", None) or [])
        sk = [p for p in roster if is_available(p) and not _is_goalie(p)]
        go = [p for p in roster if is_available(p) and _is_goalie(p)]
        surplus = []
        if need_skaters > 0 and len(go) > DRESSED_GOALIES_MIN:
            # demote at most the excess over the dressed minimum
            excess = len(go) - DRESSED_GOALIES_MIN
            surplus = sorted(
                go, key=lambda p: (
                    0 if bool(getattr(getattr(p, "contract", None),
                                      "two_way", False)) else 1,
                    _player_nhl_salary(p)))[:excess]
        if need_goalies > 0 and len(sk) > DRESSED_SKATERS_MIN:
            excess = len(sk) - DRESSED_SKATERS_MIN
            surplus.extend(sorted(
                sk, key=lambda p: (
                    0 if bool(getattr(getattr(p, "contract", None),
                                      "two_way", False)) else 1,
                    _player_nhl_salary(p)))[:excess])
        from waiver_logic import is_waiver_eligible
        return [p for p in surplus
                if not is_emergency_filler(p)
                and not is_waiver_eligible(p)
                and not bool(getattr(getattr(p, "contract", None),
                                     "no_movement_clause", False))]
    except Exception:
        return []


def recall_coverage(team, need_skaters=0, need_goalies=0):
    """Can normal AHL recalls FULLY cover this shortfall, legally?

    Simulates the recall order against position need, cumulative cap
    headroom, and 23-man slots (IR-eligible injured players count as
    freeable slots -- the emergency path stashes them first). Returns
    (fully_coverable, fitting_candidates_in_order).

    This is the recurrence fix: the old gate treated ANY recallable
    farm player as a reason to hard-block and withhold fillers, even
    when the farm held one skater against a four-skater hole, only
    skaters against a goalie hole, or nobody who fit under the cap /
    23-man limit. The picker then dead-ended and the blocker re-fired
    every day. Now the blocker only surfaces when recalls can actually
    finish the job; otherwise the emergency cascade covers the rest.
    Never raises."""
    try:
        sk_need, go_need = int(need_skaters or 0), int(need_goalies or 0)
        if sk_need <= 0 and go_need <= 0:
            return True, []
        headroom = _cap_headroom(team)
        slots = _slots_free(team)
        try:
            slots += len(ir_quick_fix_candidates(team))
        except Exception:
            pass
        # Surplus dressed bodies (3rd goalie etc.) can be paper-
        # demoted to free a slot and cap room for the recall.
        _surplus = _surplus_demotion_candidates(team, sk_need, go_need)
        slots += len(_surplus)
        if headroom is not None:
            # Demotion relief is AAV - buried, not the full salary.
            headroom += sum(_player_nhl_salary(p) - _buried_charge(p)
                            for p in _surplus)
        spent = 0
        fitting = []
        for p in recall_candidates(team, sk_need, go_need):
            if sk_need <= 0 and go_need <= 0:
                break
            if _is_goalie(p):
                if go_need <= 0:
                    continue
            elif sk_need <= 0:
                continue
            if len(fitting) >= slots:
                break
            sal = _player_nhl_salary(p) - _buried_charge(p)
            if headroom is not None and spent + sal > headroom:
                continue
            fitting.append(p)
            spent += sal
            if _is_goalie(p):
                go_need -= 1
            else:
                sk_need -= 1
        return (sk_need <= 0 and go_need <= 0), fitting
    except Exception:
        return False, []


def _move_to_nhl(team, player, source_list=None):
    """Move a real player onto the NHL roster (recall/claim/loan/signing
    share this): off his source list, onto team.roster, back-pointer and
    audition/arrival stamps set. Never raises."""
    try:
        if source_list is not None:
            remove_player_identity(source_list, player)
        roster = getattr(team, "roster", None)
        if roster is not None and not contains_player_identity(
                roster, player):
            roster.append(player)
        try:
            player.team_name = getattr(team, "team_name", None)
        except Exception:
            pass
        _stamp_recall_effects(team, player)
        return True
    except Exception:
        return False


def _league_min_salary() -> int:
    try:
        from salary_cap_system import league_minimum_salary
        return int(league_minimum_salary())
    except Exception:
        return 775_000


#: Healthy men a club needs to ice four lines, three pairs and a bench.
GROUP_MIN = {"F": 12, "D": 6, "G": 2}


def can_spare(team, player) -> bool:
    """May he leave without his club running short where he plays?"""
    if not _lineup_available(player):
        return True
    group = _pos_group(player)
    return sum(1 for p in _unique_players(getattr(team, "roster", None) or [])
               if _pos_group(p) == group and _lineup_available(p)
               ) > GROUP_MIN.get(group, 0)


def cover_positions(team, league=None) -> list:
    """Call up a man who plays where the club is short.

    Eighteen healthy skaters are a legal lineup even when only two of them
    are defencemen, so the cascade below never saw the hole and forwards
    played defence for weeks. A computer club now recalls a forward or a
    defender for it. With no open spot the spare end of the other group
    goes down: one who needs no waivers if there is one, else one man a day
    goes on the wire. Returns the names called up. Never raises."""
    came = []
    try:
        if _human_managed(team):
            return came
        from waiver_logic import is_waiver_eligible
        from waiver_system import demote_or_waive
        waived = False

        def healthy(group):
            return [p for p in _unique_players(team.roster)
                    if _pos_group(p) == group and _lineup_available(p)
                    and not is_emergency_filler(p)]

        for group, other in (("D", "F"), ("F", "D")):
            while len(healthy(group)) < GROUP_MIN[group]:
                man = next((p for p in recall_candidates(team, 1)
                            if _pos_group(p) == group), None)
                if man is None:
                    break
                if _slots_free(team) <= 0 or not _recall_fits_cap(team, man):
                    spare = sorted(healthy(other), key=_overall)
                    spare = spare[:max(0, len(spare) - GROUP_MIN[other])]
                    spare.sort(key=lambda p: bool(is_waiver_eligible(p)))
                    if not spare or _overall(spare[0]) >= 74:
                        break
                    if is_waiver_eligible(spare[0]):
                        if waived:
                            break
                        waived = True
                    if not demote_or_waive(team, spare[0], league=league):
                        break
                if _slots_free(team) <= 0 or not _recall_fits_cap(team, man):
                    break
                if not _move_to_nhl(team, man, team.ahl_roster):
                    break
                try:
                    from game_classes import open_stint, _team_abbr_safe
                    open_stint(man, _team_abbr_safe(team.team_name))
                except Exception:
                    pass
                came.append(getattr(man, "full_name", "?"))
    except Exception:
        pass
    return came


def ensure_legal_lineup(team, league=None, app=None, rng=None,
                        allow_fa_signings=True):
    """Guarantee a dressable 18+2, whatever the crisis. The cascade, in
    real-club order, each step re-checking the shortfall and never
    creating a cap or 23-man violation of its own:

      1. IR/LTIR stash of eligible injured players, but only when
         23-man slots (or cap room) are actually needed.
      2. Normal AHL recalls that fit cap + slots.
      3. Emergency recalls: farm players blocked ONLY by the new-CBA
         paper rule (assigned, no AHL game yet) -- the real NHL
         emergency-recall exemption. Marked, auto-returned when the
         lineup heals.
      4. (No waiver claims: the wire runs on its own clock and priority.)
      5. Emergency free-agent signing: best available FA who fits
         cap + slots + 50-SPC, at his asking/existing salary (never
         below league minimum -- no star-for-minimum exploit).
         Skipped entirely when allow_fa_signings=False (the Jul 1
         rollover: the market must still be there when the human GM
         opens free agency -- recalls/waivers/loans/fillers cover
         the dress minimum, real signings wait for the daily tick).
         Players with a live UFA consideration are refused either
         way: an instant signing must not preempt an open bid.
      6. Emergency loan of a surplus farm player from another club
         (donor keeps >=18 farm players). Marked, auto-returned.
      7. League emergency fillers for whatever remains -- cap/23/SPC
         exempt by construction, so a legal lineup is ALWAYS reachable
         and the day can never softlock on dress_minimum.

    Returns a report dict of counts + names per step. Identical rule
    for user and AI. Never raises."""
    report = {"ir": 0, "recalled": [], "emergency_recalled": [],
              "signings": [], "loans": [],
              "summoned": []}
    # Shortfall cache: _want() is asked once per candidate in the
    # waiver/FA/loan scans (~1,200 FAs x every short club at rollover)
    # and each ask used to re-scan the roster via lineup_shortfall
    # (21k calls in one _start_offseason profile). The shortfall only
    # changes when this cascade moves a body, so cache it and
    # invalidate on every mutation below; slots/headroom ride along
    # for the same reason (_fits per candidate).
    _cache = {"need": None, "slots": None, "headroom": None,
              "headroom_set": False}

    def _invalidate():
        _cache["need"] = None
        _cache["slots"] = None
        _cache["headroom"] = None
        _cache["headroom_set"] = False

    def _need():
        if _cache["need"] is None:
            _cache["need"] = lineup_shortfall(team)
        return _cache["need"]

    def _dressable():
        sk, go = _need()
        return sk <= 0 and go <= 0

    def _slots():
        if _cache["slots"] is None:
            _cache["slots"] = _slots_free(team)
        return _cache["slots"]

    def _headroom():
        if not _cache["headroom_set"]:
            _cache["headroom"] = _cap_headroom(team)
            _cache["headroom_set"] = True
        return _cache["headroom"]

    try:
        if team is None or _dressable():
            return report
        # Perf/loop fix (Dec24): fillers demoted/stashed into ahl_roster
        # by other paths (worst-player demotions pick the ~58-ovr
        # filler first) left the club short, so the cascade minted
        # ~2 NEW fillers/day for cap-stuck clubs (farm 35->101 in the
        # soak). League fillers are not farm assets -- reclaim them
        # onto the NHL roster before running the cascade.
        try:
            _farm = getattr(team, "ahl_roster", None)
            _ros = getattr(team, "roster", None)
            if _farm is not None and _ros is not None:
                for _p in list(_farm):
                    if _dressable():
                        break
                    if is_emergency_filler(_p) and is_available(_p):
                        remove_player_identity(_farm, _p)
                        if not contains_player_identity(_ros, _p):
                            _ros.append(_p)
                        _invalidate()
                        report.setdefault("reclaimed_fillers", []).append(
                            getattr(_p, "full_name", "?"))
                if _dressable():
                    return report
        except Exception:
            pass
        if league is None and app is not None:
            league = getattr(app, "league", None)
        rng = rng or random  # career stream (rng_state.py)

        def _want(p):
            sk, go = _need()
            return go > 0 if _is_goalie(p) else sk > 0

        def _fits(p, salary=None, own_farm=False):
            if _slots() <= 0:
                return False
            headroom = _headroom()
            if headroom is None:
                return False  # fail closed; fillers cover the hole
            if salary is not None:
                sal = int(salary)
            elif own_farm:
                # Already counts his buried charge: only the
                # increment is new gate money.
                sal = _player_nhl_salary(p) - _buried_charge(p)
            else:
                sal = _player_nhl_salary(p)
            return sal <= headroom

        # 1. Free slots/room via IR only when actually needed.
        sk, go = _need()
        headroom = _headroom()
        if _slots() < sk + go or (
                headroom is not None
                and headroom < _league_min_salary()):
            try:
                n, _who = apply_ir_quick_fix(
                    team, _current_date(app) if app is not None else None)
                report["ir"] = n
                if n:
                    _invalidate()
            except Exception:
                pass

        # 1b. Paper-demote surplus dressed bodies (3rd goalie while
        # skaters are short, etc.) when slots/cap block the recall.
        sk, go = _need()
        _hr = _headroom()
        if (sk or go) and (_slots() < sk + go
                           or (_hr is not None
                               and _hr < _league_min_salary())):
            for _p in _surplus_demotion_candidates(team, sk, go):
                if _slots() >= sk + go and (
                        _headroom() is None
                        or _headroom() >= _league_min_salary()):
                    break
                try:
                    roster = getattr(team, "roster", None)
                    ahl = getattr(team, "ahl_roster", None)
                    if roster is not None and ahl is not None \
                            and contains_player_identity(roster, _p):
                        remove_player_identity(roster, _p)
                        if not contains_player_identity(ahl, _p):
                            ahl.append(_p)
                        _invalidate()
                        report.setdefault("surplus_demoted", []).append(
                            getattr(_p, "full_name", "?"))
                except Exception:
                    continue

        # 2. Normal recalls.
        sk, go = _need()
        if sk or go:
            # recall_best_available checks cap but not 23-man slots;
            # cap the ask at the slots actually open.
            slots = _slots()
            ask_sk = min(sk, slots)
            ask_go = min(go, max(0, slots - ask_sk))
            got = recall_best_available(team, ask_sk, ask_go, rng=rng)
            if got:
                _invalidate()
            report["recalled"] = [getattr(p, "full_name", "?")
                                  for p in got]

        # 3. Emergency recalls (paper-rule exemption).
        if not _dressable():
            for p in list(getattr(team, "ahl_roster", None) or []):
                if _dressable():
                    break
                try:
                    if not is_available(p) or is_emergency_filler(p):
                        continue
                    if not _recall_block_reason(p):
                        continue  # normal recall territory, already tried
                    if int(getattr(p, "ahl_games_since_assignment", 1)
                           or 0) != 0:
                        continue  # blocked for some other reason
                    if not _want(p) or not _fits(p, own_farm=True):
                        continue
                    if _move_to_nhl(team, p,
                                    getattr(team, "ahl_roster", None)):
                        _invalidate()
                        p.emergency_recall = True
                        report["emergency_recalled"].append(
                            getattr(p, "full_name", "?"))
                except Exception:
                    continue

        # 5. Emergency FA signing (cheapest fitting, real asking price).
        # Cap/slot-stuck clubs cannot fit ANY signing or loan (_fits
        # False for every candidate): skip the 1,200-FA pool sort and
        # the all-farms donor scan instead of re-running them daily
        # for a guaranteed-empty result. Fillers (step 7) still cover.
        _hr5 = _headroom()
        _can_fit_real = _slots() > 0 and (
            _hr5 is None or _hr5 >= _league_min_salary())
        if allow_fa_signings and not _dressable() \
                and league is not None and _can_fit_real:
            _live_bids = live_ufa_consideration_ids(league)
            from exploit_rulings_pd21 import market_first_blocks
            _mkt_day = (getattr(app, "current_date", None)
                        or getattr(league, "current_date", None))
            pool = []
            for p in list(getattr(league, "free_agents", None) or []):
                try:
                    if bool(getattr(p, "is_injured", False)):
                        continue
                    if bool(getattr(p, "season_ineligible", False)):
                        continue
                    if bool(getattr(p, "retired", False)):
                        continue
                    if is_emergency_filler(p) or not _want(p):
                        continue
                    if getattr(p, "id", None) in _live_bids:
                        continue  # open bid: never preempt it
                    if market_first_blocks(perceived_overall(p, team),
                                           _mkt_day):
                        continue  # Jul 1-14: bid for him instead
                    # Signing legality the cascade used to skip
                    # (lane2 round 3): Dec-1 ineligibility, the
                    # buyout re-sign ban, and the draft lock all
                    # bind emergency signings too.
                    if not can_sign_player(p)[0]:
                        continue
                    try:
                        from buyout_window import \
                            buyout_re_sign_banned as _banned
                        _today = (getattr(app, "current_date", None)
                                  or getattr(league, "current_date", None))
                        if _banned(p, getattr(team, "team_name", ""),
                                   _today):
                            continue
                    except Exception:
                        pass
                    try:
                        from draft_generator import \
                            player_locked_by_draft as _locked
                        if _locked(p):
                            continue
                    except Exception:
                        pass
                    ask = 0
                    for attr in ("asking_salary", "salary_demand",
                                 "expected_salary"):
                        ask = int(getattr(p, attr, 0) or 0)
                        if ask:
                            break
                    if not ask:
                        ask = _player_nhl_salary(p)
                    # Price floor = the shared ask curve at perceived
                    # overall. The stale expired-contract salary
                    # alone let a crisis club sign the best FA in
                    # the pool at his old minimum (docstring above
                    # promised no star-for-minimum; it lied).
                    try:
                        from salary_cap_system import \
                            base_ask_dollars as _bad
                        from salary_cap_system import \
                            market_pricing_overall as _mpo
                        _pos = str(getattr(
                            getattr(p, "primary_position", None),
                            "value", "") or "")
                        ask = max(ask, int(_bad(
                            int(_mpo(p)),
                            int(getattr(p, "age", 27) or 27),
                            position=_pos)))
                    except Exception:
                        pass
                    if market_first_blocks(0, _mkt_day, ask):
                        continue
                    pool.append((max(_league_min_salary(), ask), p))
                except Exception:
                    continue
            # Best available who fits, not cheapest-first: cheapest-first
            # signed replacement scrubs while NHL-calibre FAs sat unsigned
            # (pool lane). _fits below still enforces cap/slots per name.
            pool.sort(key=lambda x: -perceived_overall(x[1], team))
            for salary, p in pool:
                if _dressable():
                    break
                try:
                    if not _want(p) or not _fits(p, salary=salary):
                        continue
                    if spc_count(team) >= SPC_LIMIT and not make_spc_room(
                            team, league,
                            incoming_ovr=perceived_overall(p, team)):
                        break
                    from game_classes import Contract
                    p.contract = Contract(salary=int(salary),
                                          years_remaining=1)
                    fa = getattr(league, "free_agents", None)
                    if _move_to_nhl(team, p, fa):
                        _invalidate()
                        p.emergency_signing = True
                        report["signings"].append(
                            getattr(p, "full_name", "?"))
                except Exception:
                    continue

        # 6. Emergency loan from a surplus farm.
        if not _dressable() and league is not None \
                and _can_fit_real:
            donors = []
            for t in (getattr(league, "teams", None) or []):
                try:
                    # Never from a human club's farm (the user's or a
                    # multiplayer client's): that is an AI move on a
                    # roster a person runs.
                    if t is team or _human_managed(t):
                        continue
                    farm = list(getattr(t, "ahl_roster", None) or [])
                    if len(farm) <= 18:
                        continue  # donor keeps a working farm
                    for p in farm:
                        if (is_available(p)
                                and not is_emergency_filler(p)
                                and not _recall_block_reason(p)):
                            donors.append((t, p))
                except Exception:
                    continue
            donors.sort(key=lambda x: perceived_overall(x[1], team),
                        reverse=True)
            for donor, p in donors:
                if _dressable():
                    break
                try:
                    if len(getattr(donor, "ahl_roster", None) or []) <= 18:
                        continue
                    if not _want(p) or not _fits(p):
                        continue
                    home_name = getattr(p, "team_name", None) or getattr(
                        donor, "team_name", None)
                    if _move_to_nhl(team, p,
                                    getattr(donor, "ahl_roster", None)):
                        _invalidate()
                        p.emergency_loan_from = getattr(
                            donor, "team_name", "?")
                        p.emergency_loan_home_name = home_name
                        report["loans"].append(
                            getattr(p, "full_name", "?"))
                except Exception:
                    continue

        # 7. Fillers: the guarantee.
        if not _dressable():
            summoned = summon_emergency_fillers(team, rng)
            report["summoned"] = [getattr(p, "full_name", "?")
                                  for p in summoned]
    except Exception:
        pass
    return report


def _notify_emergency_cover(app, team, report):
    """FYI note for an auto-covered shortfall (news + inbox). The day
    was NOT blocked -- this just tells the GM what the league office /
    his staff did so he can undo the human-decision parts later.
    Never raises."""
    try:
        bits = []
        if report.get("ir"):
            bits.append(f"{report['ir']} injured player(s) to IR/LTIR")
        for key, label in (("recalled", "recalled"),
                           ("emergency_recalled", "emergency-recalled"),
                           ("signings", "signed as emergency free agent"),
                           ("loans", "loaned in"),
                           ("summoned", "Emergency fill-ins summoned")):
            names = report.get(key) or []
            if names:
                bits.append(f"{label}: {', '.join(names)}")
        if not bits:
            return
        story = ("Lineup emergency covered so you can dress 18+2 -- "
                 + "; ".join(bits) + ".")
        date = _current_date(app)
        try:
            log = getattr(app, "news_log", None)
            if isinstance(log, list):
                log.append({"date": date, "story": f"🆘 {story}"})
        except Exception:
            pass
        try:
            from game_classes import EmailMessage
            msg = EmailMessage(
                sender="League Office",
                sender_type="System",
                subject=("Emergency fill-ins summoned"
                         if report.get("summoned")
                         else "Lineup emergency covered"),
                content=(story + "\n\nEmergency recalls, loans and "
                         "fill-ins return/release automatically once "
                         "your lineup is healthy. Signings are "
                         "yours to keep or move."),
                category="Roster",
                is_important=False,
                requires_response=False,
                action_type="emergency_lineup_covered",
            )
            _mail(app, team, msg)
        except Exception:
            pass
    except Exception:
        pass


def ensure_dressed_lineup_auto(team, notify=None):
    """Eastside-style auto: if the club can't dress 18+2, summon exactly
    the shortfall (team back-pointers guaranteed) and hand the summoned
    list to `notify(list)` when given. No-op on a healthy lineup.
    Identical rule for user and AI. Never raises."""
    summoned = []
    try:
        if can_dress_lineup(team):
            return summoned
        summoned = summon_emergency_fillers(team)
        if summoned and notify is not None:
            try:
                notify(summoned)
            except Exception:
                pass
    except Exception:
        pass
    return summoned


def ensure_goalie(team):
    """A game can't start without someone in net: when no goalie on the
    roster can play (an injury or a trade since the daily pass), bring in
    the emergency one. Returns who came. Never raises."""
    try:
        if dressable_goalies(team) > 0:
            return []
        return summon_emergency_fillers(team, sk_need=0, go_need=1)
    except Exception:
        return []


def _notify_filler_summon(app, team, summoned):
    """FYI note for an auto-summon (Eastside-style): news_log + inbox.
    Not a blocker. Never raises."""
    try:
        sk = sum(1 for p in (summoned or []) if not _is_goalie(p))
        go = sum(1 for p in (summoned or []) if _is_goalie(p))
        bits = []
        if sk:
            bits.append(f"{sk} skater{'s' if sk != 1 else ''}")
        if go:
            bits.append(f"{go} goalie{'s' if go != 1 else ''}")
        story = (f"Emergency fill-ins summoned: {', '.join(bits)} -- "
                 f"league-minimum, released automatically when your lineup "
                 f"is healthy.")
        date = _current_date(app)
        try:
            log = getattr(app, "news_log", None)
            if isinstance(log, list):
                log.append({"date": date, "story": f"🆘 {story}"})
        except Exception:
            pass
        try:
            from game_classes import EmailMessage
            msg = EmailMessage(
                sender="League Office",
                sender_type="System",
                subject="Emergency fill-ins summoned",
                content=(story + "\n\nThey're league-exception recalls -- "
                         "they don't count against the 23-man roster or the "
                         "50-contract limit, and they leave automatically "
                         "once you can dress a full lineup without them."),
                category="Roster",
                is_important=False,
                requires_response=False,
                action_type="emergency_fillers_summoned",
            )
            _mail(app, None, msg)
        except Exception:
            pass
    except Exception:
        pass


def release_unneeded_fillers(team, league=None):
    """Release/return emergency help the club no longer needs to dress
    a lineup: league fillers are released, emergency loans go back to
    their home farm, paper-rule emergency recalls return to the AHL.
    Waiver claims and emergency signings are real acquisitions and stay.
    Returns the count released/returned."""
    released = 0
    try:
        roster = getattr(team, "roster", None)
        if roster is None:
            return 0
        # Fillers sitting in the farm are generated bodies, not assets
        # (recall_candidates excludes them): drop outright so they
        # cannot accumulate between rollover prunes. The NHL-roster
        # reclaim in ensure_legal_lineup runs before this in the
        # compliance order when the club is actually short.
        try:
            _farm = getattr(team, "ahl_roster", None)
            if _farm is not None and can_dress_lineup(team):
                _kept = [p for p in _farm if not is_emergency_filler(p)]
                released += len(_farm) - len(_kept)
                if len(_kept) != len(_farm):
                    team.ahl_roster = _kept
        except Exception:
            pass
        def _kind(p):
            if getattr(p, "emergency_loan_from", None):
                return 0  # borrowed player goes home first
            if is_emergency_filler(p):
                return 1
            if getattr(p, "emergency_recall", False):
                return 2
            return 3
        for p in sorted(list(roster), key=_kind):
            if _kind(p) == 3:
                continue
            roster.remove(p)
            if not can_dress_lineup(team):
                roster.append(p)  # still needed -- put him back
                continue
            released += 1
            try:
                if getattr(p, "emergency_loan_from", None):
                    home = None
                    if league is not None:
                        for t in (getattr(league, "teams", None) or []):
                            if getattr(t, "team_name", None) == \
                                    p.emergency_loan_from:
                                home = t
                                break
                    farm = getattr(home, "ahl_roster", None)
                    if farm is None:
                        # His club cannot be found right now: he stays on
                        # loan instead of becoming the borrower's.
                        roster.append(p)
                        released -= 1
                        continue
                    if p not in farm:
                        farm.append(p)
                    p.team_name = getattr(
                        p, "emergency_loan_home_name", None) or getattr(
                        home, "team_name", None)
                    p.emergency_loan_from = None
                    p.__dict__.pop("emergency_loan_home_team", None)
                    p.emergency_loan_home_name = None
                    p.nhl_audition = None
                elif getattr(p, "emergency_recall", False):
                    farm = getattr(team, "ahl_roster", None)
                    if farm is not None and p not in farm:
                        farm.append(p)
                    p.emergency_recall = False
                    p.nhl_audition = None
                    try:
                        import ahl_system as _ahl_stamp
                        _ahl_stamp.stamp_ahl_assignment(p)
                    except Exception:
                        pass
            except Exception:
                pass
    except Exception:
        pass
    return released


def release_all_fillers(team):
    """July sweep: no fillers carry over the summer."""
    try:
        roster = getattr(team, "roster", None)
        if roster is None:
            return 0
        n = 0
        for p in list(roster):
            if is_emergency_filler(p):
                try:
                    roster.remove(p)
                    n += 1
                except Exception:
                    pass
        return n
    except Exception:
        return 0


# --- Dec 1 ineligibility (true NHL) ---------------------------------------------
def _current_date(app):
    for attr in ("current_date", "game_date"):
        try:
            d = getattr(app, attr, None)
            if d is not None and hasattr(d, "month"):
                return d
        except Exception:
            pass
    gm = getattr(app, "game_manager", None)
    for attr in ("current_date", "game_date"):
        try:
            d = getattr(gm, attr, None) if gm is not None else None
            if d is not None and hasattr(d, "month"):
                return d
        except Exception:
            pass
    return None


def _is_qualified_unsigned_rfa(player):
    """Qualified (QO extended) but never signed: rights retained, no deal."""
    try:
        if not bool(getattr(player, "qo_extended", False)):
            return False
        c = getattr(player, "contract", None)
        return int(getattr(c, "years_remaining", 0) or 0) <= 0
    except Exception:
        return False


def apply_dec1_ineligibility(league, current_date):
    """True NHL: a qualified-but-unsigned RFA past Dec 1 can't play the rest
    of that season. Rights are retained -- he just sits. Returns count."""
    n = 0
    try:
        if current_date is None:
            return 0
        # Stamp once the calendar reaches Dec 1 and for the rest of
        # that season (Dec-Jun): a save/sim that jumps Nov 30 -> Jan
        # (phase boundary) must not skip the stamp forever.
        # Idempotent: skips players already stamped, daily-safe.
        _m = int(getattr(current_date, "month", 0) or 0)
        _d = int(getattr(current_date, "day", 0) or 0)
        if not ((_m == DEC1_MONTH and _d >= DEC1_DAY) or 1 <= _m <= 6):
            return 0
        for team in (getattr(league, "teams", None) or []):
            for p in _all_players(team):
                try:
                    if (not bool(getattr(p, "season_ineligible", False))
                            and _is_qualified_unsigned_rfa(p)):
                        p.season_ineligible = True
                        n += 1
                except Exception:
                    continue
    except Exception:
        pass
    return n


# --- July: unsigned UFAs leave (the structural fix) ------------------------------
def july_release_unsigned_ufas(league, app=None):
    """True NHL: on July 1, unsigned UFAs (expired contracts) come off the
    roster AND off the cap -- for the user team too. This is the structural
    fix for Sim A's $31.36M phantom overage (expired deals piling up for
    five seasons because nothing ever moved them). RFAs are untouched:
    rights retained, handled by the QO flow. Returns {team_name: [names]}."""
    released = {}
    try:
        import rfa_system as _rfa
    except Exception:
        return released
    try:
        user_team = None
        for team in (getattr(league, "teams", None) or []):
            try:
                from rfa_system import _is_user_team as _isut
                if _isut(team):
                    user_team = team
                    break
            except Exception:
                pass
        if user_team is None and app is not None:
            user_team = getattr(app, "user_team", None)
        for team in list(getattr(league, "teams", None) or []):
            # AI clubs already release non-core UFAs in process_rfa_offseason
            # §4; run the sweep for every club so stragglers (and the user)
            # are covered identically.
            walked = []
            org = [p for name in ("roster", "ahl_roster", "prospects")
                   for p in (getattr(team, name, None) or [])]
            for p in _unique_players(org):
                try:
                    if not _rfa.contract_expired(p):
                        continue
                    if _rfa.is_rfa(p):
                        continue  # rights retained -- QO flow owns him
                    if is_emergency_filler(p):
                        continue  # July sweep handles fillers separately
                    name = getattr(p, "full_name",
                                   getattr(p, "name", "Unknown"))
                    _rfa._move_to_free_agents(league, p)
                    walked.append(name)
                except Exception:
                    continue
            if walked:
                try:
                    released[getattr(team, "team_name", "?")] = walked
                except Exception:
                    pass
        # Tell the user what happened (FYI, Eastside-style -- not a blocker).
        if app is not None and user_team is not None:
            try:
                tname = getattr(user_team, "team_name", "")
                names = released.get(tname, [])
                if names:
                    _notify_user_ufa_release(app, names)
            except Exception:
                pass
    except Exception:
        pass
    return released


def _notify_user_ufa_release(app, names):
    try:
        from game_classes import EmailMessage
    except Exception:
        return
    try:
        shown = ", ".join(names[:8])
        if len(names) > 8:
            shown += f", +{len(names) - 8} more"
        msg = EmailMessage(
            sender="League Office",
            sender_type="System",
            subject=f"July 1: {len(names)} unsigned player(s) hit free agency",
            content=("Your unsigned unrestricted free agents are now free "
                     "agents -- off your roster and off your cap, as of "
                     "July 1:\n" + shown + "\n\nYou can re-sign any of them "
                     "from the free-agent market."),
            category="Contracts",
            is_important=False,
            requires_response=False,
            action_type="ufa_release_notice",
        )
        _mail(app, None, msg)
    except Exception:
        pass


# --- Stored-lineup scrub -------------------------------------------------------
def _pos_group(p):
    # Pass8 laneC perf: direct attrs, identical coalescing (missing
    # primary_position/value -> "" -> "F"; non-AttributeError from a
    # property propagates as getattr would).
    try:
        pp = p.primary_position
    except AttributeError:
        return "F"
    try:
        v = str(pp.value or "")
    except AttributeError:
        # Plain-string positions ("GOALIE"/"G"/"LD") from packs/imports
        # have no .value; normalize instead of defaulting to forward.
        v = str(pp or "")
    v = v.upper()
    if v in ("G", "GOALIE", "GOALTENDER"):
        return "G"
    if v in ("D", "LD", "RD", "DEFENSE", "LEFT_DEFENSE", "RIGHT_DEFENSE"):
        return "D"
    return "F"


def _expired_contract(p):
    """True only for a real expired deal: a contract object carrying an
    explicit years_remaining <= 0. Contract-less synthetic players (no
    contract attr, or a stub without years_remaining) are NOT expired --
    requiring a live deal from them emptied GM lines in synthetic
    rosters, which is why slot validity used to ignore contracts
    entirely. That blanket ignore dressed 107 unsigned players at the
    Jul 1 2027 rollover census (lineup_unavailable): an unsigned RFA
    cannot dress until he signs, so his slot belongs to a signed body
    (coach upgrade draws him back in once signed, if he earns it)."""
    c = getattr(p, "contract", None)
    if c is None or not hasattr(c, "years_remaining"):
        return False
    try:
        return int(getattr(c, "years_remaining", 0) or 0) <= 0
    except Exception:
        return False


def _lineup_available(p):
    # Dressability for lineup slots: healthy, eligible, not on an
    # expired contract (see _expired_contract for the synthetic
    # carve-out), and not on the waiver wire. The wire exclusion is
    # the residual after the Jul 1 rollover fix: scrub/line-build
    # kept 46 waiver-wire players dressed league-wide because this
    # predicate (unlike is_available / ir_system.dress_eligible)
    # never checked on_waivers -- a player waived during rollover
    # compliance/floor demotions stayed in his slot, and the coach
    # upgrade pool could even promote a wire scratch into the lines.
    # On the wire he is in transit to the AHL; he cannot dress.
    return (not _expired_contract(p)
            and not bool(getattr(p, "on_waivers", False))
            and not bool(getattr(p, "is_injured", False))
            and not bool(getattr(p, "season_ineligible", False))
            and str(getattr(p, "ir_status", "None") or "None")
            not in ("IR", "LTIR")
            and not (getattr(p, "suspension_games_remaining", 0) or 0))


def _injured_fillable(p):
    # Tier-2 dressability: hurt but not hard-ineligible. When no healthy
    # body remains for a slot, an injured player dresses last (the
    # native/backend Auto Best builders already do this; scrub dropping
    # him left Edmonton with 1 goalie and Detroit/Minnesota at 11F on
    # the real Boston save). IR/LTIR, suspended and season-ineligible
    # players never dress. The sim still skips injured skaters on the
    # ice; the stored slot is filled so the lineup is complete and he
    # is dressed the day he recovers. Waiver-wire players are hard-
    # ineligible here too: an injured man on the wire is in transit
    # to the AHL, not an emergency body -- the slot stays empty.
    return (bool(getattr(p, "is_injured", False))
            and not bool(getattr(p, "on_waivers", False))
            and not _expired_contract(p)
            and not bool(getattr(p, "season_ineligible", False))
            and str(getattr(p, "ir_status", "None") or "None")
            not in ("IR", "LTIR")
            and not (getattr(p, "suspension_games_remaining", 0) or 0))


def scrub_team_lineup(team, lineup=None, write_back=True,
                      injured_fill=True):
    """Replace invalid dressed slots in a stored lineup; return (lineup, fixed).

    Followup root (2026-12-24): a lineup built once was dressed all season
    -- injured / traded / demoted / duplicated players kept their slots
    (GameSim's nested fallback and best-available fill never re-checked),
    which froze star deployment, inflated Art Ross/standings spread, and
    flooded invariant_checker with lineup_not_on_roster/unavailable.
    Valid slots keep their order (GM lines are law where legal); invalid
    slots take the best available undressed roster player from the same
    position group; only when no healthy body remains does an injured
    (not IR/suspended/ineligible) player dress last, else None.
    injured_fill=False (the human club): never auto-dress an injured
    player -- the slot stays honestly empty for the GM to fill, since
    an auto-dressed injured man is unsaveable in Lines and blocks
    Continue (ineligible_dressed). AI clubs keep the tier-2 fill so
    their stored lineup stays complete. PP/PK
    duplicates vs EV are legal; duplicates within a unit are not.
    Nested is the working representation; flatten_lineup syncs the
    sim-flat and native editor keys from it before returning, so all
    three representations agree slot for slot. Never raises.
    """
    fixed = 0
    try:
        if lineup is None:
            lineup = getattr(team, "lineup", None)
        if not isinstance(lineup, dict) or not lineup:
            return lineup, 0
        roster = _unique_players(getattr(team, "roster", None) or [])
        by_id = {}
        for p in roster:
            by_id.setdefault(getattr(p, "id", id(p)), p)
        # Reconstruct nested groups from flat keys when nested is absent
        # (sim-flat first -- what the sim dressed -- native editor keys
        # as fallback; Boston's save carried native+sim-flat, no nested).
        if not lineup.get("Forwards"):
            lines = []
            for i in range(1, 5):
                line = [lineup.get(f"F{i}_{k}") or lineup.get(f"{k}{i}")
                        for k in ("LW", "C", "RW")]
                if any(line):
                    lines.append(line)
            if lines:
                lineup["Forwards"] = lines
        if not lineup.get("Defense"):
            pairs = []
            for i in range(1, 4):
                pair = [lineup.get(f"D{i}_L") or lineup.get(f"D{2 * i - 1}"),
                        lineup.get(f"D{i}_R") or lineup.get(f"D{2 * i}")]
                if any(pair):
                    pairs.append(pair)
            if pairs:
                lineup["Defense"] = pairs
        if not lineup.get("Goalies"):
            gs = [lineup.get("G1"), lineup.get("G2")]
            if any(gs):
                lineup["Goalies"] = gs
        # Same for PP/PK: without a nested unit the scrub never
        # validated special teams and flatten never synced their flat
        # keys, so an injured/off-roster PP player lingered in the
        # editor (and a valid PP choice must survive an EV upgrade
        # swap -- PP2 keeping the EV-scratched winger is a unit choice,
        # not desync, as long as every representation says so).
        for _u in ("PP1", "PP2"):
            if not isinstance(lineup.get(_u), dict):
                _fw = [lineup.get(f"{_u}_{k}") or lineup.get(f"{_u}_F_{k}")
                       for k in ("LW", "C", "RW")]
                _df = [lineup.get(f"{_u}_D1") or lineup.get(f"{_u}_D_L"),
                       lineup.get(f"{_u}_D2") or lineup.get(f"{_u}_D_R")]
                if any(_fw) or any(_df):
                    lineup[_u] = {"Forwards": _fw, "Defense": _df}
        for _u in ("PK1", "PK2"):
            if not isinstance(lineup.get(_u), dict):
                _fw = [lineup.get(f"{_u}_F1"), lineup.get(f"{_u}_F2")]
                _df = [lineup.get(f"{_u}_D1") or lineup.get(f"{_u}_D_L"),
                       lineup.get(f"{_u}_D2") or lineup.get(f"{_u}_D_R")]
                if any(_fw) or any(_df):
                    lineup[_u] = {"Forwards": _fw, "Defense": _df}
        if not (lineup.get("Forwards") or lineup.get("Defense")
                or lineup.get("Goalies")):
            return lineup, 0

        def _valid(p, seen):
            if p is None:
                return None
            rp = by_id.get(getattr(p, "id", None))
            if rp is None or id(rp) in seen or not _lineup_available(rp):
                return None
            return rp

        # First pass: keep valid EV/goalie slots, mark holes. Original
        # occupants are remembered so re-dressing the same injured
        # player as the tier-2 fill (below) is not counted as a fix
        # on every scrub -- second call must report 0 changes.
        groups = []
        orig = {}
        seen = set()
        for key, width, count in (("Forwards", 3, 4), ("Defense", 2, 4)):
            units = []
            for unit in (lineup.get(key) or [])[:count]:
                row = []
                orow = []
                for j in range(width):
                    p = unit[j] if isinstance(unit, (list, tuple)) \
                        and j < len(unit) else None
                    orow.append(by_id.get(getattr(p, "id", None))
                                if p is not None else None)
                    rp = _valid(p, seen)
                    if rp is not None:
                        seen.add(id(rp))
                    row.append(rp)
                units.append(row)
                orig[id(row)] = orow
            while len(units) < (4 if key == "Forwards" else 3):
                row = [None] * width
                units.append(row)
                orig[id(row)] = [None] * width
            groups.append((key, units))
        goalies = []
        gorig = []
        for j in range(2):
            p = (lineup.get("Goalies") or [None, None])[j] \
                if j < len(lineup.get("Goalies") or []) else None
            gorig.append(by_id.get(getattr(p, "id", None))
                         if p is not None else None)
            rp = _valid(p, seen)
            if rp is not None and _pos_group(rp) == "G":
                seen.add(id(rp))
            else:
                rp = None
            goalies.append(rp)

        pool = [p for p in roster
                if id(p) not in seen and _lineup_available(p)]
        pool.sort(key=lambda p: -_overall(p))
        # Tier 2: injured-but-not-hard-ineligible, dressed only into
        # slots the healthy pool cannot fill (healthy first, always).
        hurt_pool = [p for p in roster
                     if injured_fill and id(p) not in seen
                     and _injured_fillable(p)]
        hurt_pool.sort(key=lambda p: -_overall(p))

        def _take_from(cands, group):
            for i, p in enumerate(cands):
                if _pos_group(p) == group:
                    return cands.pop(i)
            if group in ("F", "D"):  # emergency skater, never a goalie
                for i, p in enumerate(cands):
                    if _pos_group(p) != "G":
                        return cands.pop(i)
            return None

        def _take(group):
            return _take_from(pool, group) or _take_from(hurt_pool, group)

        # Healthy men first, everywhere; then a hurt man keeps his own
        # spot; then the hurt fill what is left. One pass over the holes
        # dealt the hurt out anew on every call.
        holes = [(row, j, "F" if key == "Forwards" else "D")
                 for key, units in groups for row in units
                 for j in range(len(row)) if row[j] is None]
        for step in ("healthy", "own", "hurt"):
            for row, j, group in holes:
                was = orig[id(row)][j]
                if row[j] is not None:
                    continue
                if step == "healthy":
                    row[j] = _take_from(pool, group)
                elif step == "hurt":
                    row[j] = _take_from(hurt_pool, group)
                elif any(p is was for p in hurt_pool):
                    hurt_pool[:] = [p for p in hurt_pool if p is not was]
                    row[j] = was
                if row[j] is not None:
                    seen.add(id(row[j]))
        # Also while a holiday sim runs the club for him: still his lines.
        theirs = (not injured_fill or _human_managed(team) or bool(
            getattr(team, "is_user_team", False)
            or getattr(team, "is_human_managed", False)))
        if theirs:
            fills = set(getattr(team, "lineup_fill_ins", None) or ())
            fills |= {str(getattr(row[j], "id", "")) for row, j, group
                      in holes if row[j] is not None
                      and _pos_group(row[j]) != group}
            team.lineup_fill_ins = fills & {
                str(getattr(p, "id", "")) for _k, units in groups
                for row in units for p in row if p is not None}
        fixed += sum(1 for row, j, _g in holes
                     if row[j] is not orig[id(row)][j])
        for key, units in groups:
            lineup[key] = units
        for j in range(2):
            if goalies[j] is None:
                rep = _take("G")
                if rep is not None:
                    goalies[j] = rep
                    seen.add(id(rep))
                    if rep is not gorig[j]:
                        fixed += 1
                elif gorig[j] is not None:
                    fixed += 1
        lineup["Goalies"] = goalies

        # Coach upgrade swap: scrub replacement is permanent, so a star
        # returning from injury stayed scratched behind his cover all
        # season (quick Art Ross 98 -> 74). Coach-held lines only (GM
        # lines are law): if a healthy scratch out-rates the worst
        # dressed skater in his group by >=2, he draws back in
        # (beta11 lane A dress-stability lever: >=4 left +2/+3 core
        # returnees scratched behind cover, suppressing GP/full-season
        # counts; >=2 restores the better player while the <=3 swap
        # bound keeps depth churn contained).
        if str(getattr(team, "line_control", "coach") or "coach") != "gm":
            # Goalies were excluded from the upgrade swap: a healthy
            # 93 OVR scratch stayed undressed behind a pre-populated
            # 82 starter forever. Same >=2 bound; dressed pair is
            # re-ordered so the better goalie is G1 (the starter).
            # Converge within one scrub: a single swap per call left
            # the second scrub still changing G2 (soak trial: dressed
            # 88/89, scratches 95/92 -> 95/89, then 95/92 next call).
            for _ in range(4):
                _gscratch = [p for p in roster
                             if id(p) not in seen
                             and _lineup_available(p)
                             and _pos_group(p) == "G"]
                _gdressed = [g for g in goalies if g is not None]
                if not _gscratch or not _gdressed:
                    break
                _gcand = max(_gscratch, key=_overall)
                _gworst = min(_gdressed, key=_overall)
                if _overall(_gcand) < _overall(_gworst) + COACH_UPGRADE_OVR_GAP:
                    break
                goalies[goalies.index(_gworst)] = _gcand
                seen.discard(id(_gworst))
                seen.add(id(_gcand))
                fixed += 1
            _gdressed = [g for g in goalies if g is not None]
            # Never reorder an injured tier-2 backup into the starter
            # slot (Edmonton: healthy 67 G1, injured 81 G2).
            if len(_gdressed) == 2 and _lineup_available(_gdressed[1]) \
                    and _overall(_gdressed[1]) \
                    >= _overall(_gdressed[0]) + COACH_UPGRADE_OVR_GAP:
                goalies = [_gdressed[1], _gdressed[0]]
                fixed += 1
            lineup["Goalies"] = goalies
            def _settle():
                """Everyone at his own position, better men higher. In a
                person's lines, only emergency fill-ins go back."""
                from auto_lineup import settle_lines
                rows = [row for key in ("Forwards", "Defense")
                        for row in (lineup.get(key) or [])]
                out = sorted((p for p in roster if id(p) not in seen
                              and _lineup_available(p)
                              and _pos_group(p) in ("F", "D")),
                             key=lambda p: -_overall(p))
                before = {id(p) for row in rows for p in row if p}
                n = settle_lines(lineup.get("Forwards") or [],
                                 lineup.get("Defense") or [], out,
                                 only=team.lineup_fill_ins if theirs
                                 else None)
                after = {id(p) for row in rows for p in row if p}
                seen.difference_update(before - after)
                seen.update(after)
                return n

            def _upgrade():
                """One scratch who clearly beats the worst man dressed in
                his own group takes that man's place."""
                for grp, want in (("Forwards", "F"), ("Defense", "D")):
                    spots = [(row, j) for row in (lineup.get(grp) or [])
                             for j, p in enumerate(row) if p is not None]
                    out = [p for p in roster if id(p) not in seen
                           and _lineup_available(p) and _pos_group(p) == want]
                    if not spots or not out:
                        continue
                    cand = max(out, key=_overall)
                    row, j = min(spots, key=lambda s: _overall(s[0][s[1]]))
                    if _overall(cand) >= (_overall(row[j])
                                          + COACH_UPGRADE_OVR_GAP):
                        seen.discard(id(row[j]))
                        row[j] = cand
                        seen.add(id(cand))
                        return 1
                return 0

            # The two steps feed each other on a thin roster, so they run
            # until neither moves anybody; the cap is a safety net.
            for _ in range(24):
                n = _settle() + _upgrade()
                fixed += n
                if not n:
                    break

        # Special teams: valid = on roster + available, unique in unit.
        # Lane C v102 (G13): repair must never CREATE a PP1+PP2 or
        # PK1+PK2 double-designation -- the old best-dressed backfill
        # put the PP1 star into every PP2 hole (32/32 generated teams),
        # stacking him on ~100% of PP deployment. A pre-existing
        # (human-designated) overlap is kept -- GM lines are law where
        # legal, and deployment share-accounts it (bulk PD-18 de-stack,
        # GameSim st_destack_excluded_ids). Backfill is role-weighted
        # like the constructed units (PP offensive blend, PK defensive
        # blend), not pure overall. Degenerate short bench: if no
        # exclusive candidate exists, skate the full unit over
        # exclusivity rather than dressing short.
        dressed = [p for _k, units in groups for row in units for p in row if p]

        def _st_ids(key):
            unit = lineup.get(key)
            out = set()
            if isinstance(unit, dict):
                for grp in ("Forwards", "Defense"):
                    for p in (unit.get(grp) or []):
                        rp = by_id.get(getattr(p, "id", None)) \
                            if p is not None else None
                        if rp is not None:
                            out.add(id(rp))
            return out

        def _st_score(q, kind):
            def _a(name):
                v = getattr(q, name, None)
                return float(v) if isinstance(v, (int, float)) else 0.0
            if kind == "PP":
                return (_a("offensive_awareness") * 0.4
                        + _a("shooting") * 0.3 + _a("passing") * 0.3)
            return (_a("defensive_awareness") * 0.4
                    + _a("shot_blocking") * 0.3 + _a("work_rate") * 0.3)

        _st_final = {}
        for unit_key in ("PP1", "PP2", "PK1", "PK2"):
            unit = lineup.get(unit_key)
            if not isinstance(unit, dict):
                continue
            sibling = unit_key[:2] + ("2" if unit_key[2] == "1" else "1")
            # Sibling already repaired -> its final members; not yet
            # repaired -> its designated members as stored.
            sibling_ids = _st_final.get(sibling)
            if sibling_ids is None:
                sibling_ids = _st_ids(sibling)
            useen = set()  # unique across F and D slots of the unit
            for grp in ("Forwards", "Defense"):
                lst = unit.get(grp)
                if not isinstance(lst, list):
                    continue
                for j, p in enumerate(lst):
                    rp = _valid(p, useen)
                    if rp is not None:
                        useen.add(id(rp))
                        lst[j] = rp
                        continue
                    if p is not None:
                        fixed += 1
                    want = "F" if grp == "Forwards" else "D"
                    # Healthy dressed only: a tier-2 injured EV fill is
                    # an emergency body, not a PP/PK option.
                    cands = [q for q in dressed
                             if id(q) not in useen and _pos_group(q) == want
                             and _lineup_available(q)]
                    exclusive = [q for q in cands
                                 if id(q) not in sibling_ids]
                    pool = exclusive or cands
                    pool.sort(key=lambda q: -_st_score(q, unit_key[:2]))
                    lst[j] = pool[0] if pool else None
                    if lst[j] is not None:
                        useen.add(id(lst[j]))
            _st_final[unit_key] = useen
        try:
            from quick_sim import flatten_lineup
            flatten_lineup(lineup)
        except Exception:
            pass
        if write_back:
            team.lineup = lineup
    except Exception:
        pass
    return lineup, fixed


def ensure_team_lines_populated(team, injured_fill=True):
    """Dress a club whose lineup is completely empty; scrub the rest.

    Root: auto_populate_team_lines was only ever called for the user
    club (setup + first Lines visit), so AI clubs post-fantasy-draft
    skated with empty lineups (93 OVR healthy scratch, empty Anaheim
    lineup) while a pre-populated club (Boston) looked fine. Empty
    lineup -> Auto Best (native builder when Qt is present, backend
    builder otherwise); existing lineup -> scrub only, which keeps
    GM-held lines law and applies the coach upgrade swap on
    coach-held lines. A GM-cleared lineup is respected. Never raises.
    Returns True when it populated an empty lineup.
    """
    try:
        if team is None or getattr(team, "_lines_cleared_by_gm", False):
            return False
        lineup = getattr(team, "lineup", None)
        populated = False
        if not (isinstance(lineup, dict)
                and any(v is not None for v in lineup.values())):
            try:
                from auto_lineup import auto_populate_team_lines
                populated = bool(auto_populate_team_lines(team))
            except Exception:
                populated = False
            if not populated:
                # Waiver-wire players never dress, even as the last
                # body for a slot (empty is honest; scrub would null
                # him anyway, but the builder must not pick him).
                roster = [p for p in _unique_players(
                    getattr(team, "roster", None) or [])
                    if not bool(getattr(p, "on_waivers", False))
                    and (injured_fill
                         or not bool(getattr(p, "is_injured", False)))]
                # Healthy first, then overall: injured dress last.
                roster.sort(key=lambda p: (not _lineup_available(p),
                                           -_overall(p)))
                used = set()

                def _take(group):
                    for p in roster:
                        if id(p) not in used and _pos_group(p) == group:
                            used.add(id(p))
                            return p
                    return None

                forwards = [[_take("F") for _ in range(3)]
                            for _ in range(4)]
                defense = [[_take("D") for _ in range(2)]
                           for _ in range(3)]
                goalies = [_take("G"), _take("G")]
                if any(p for row in forwards + defense for p in row) \
                        or any(goalies):
                    team.lineup = {"Forwards": forwards,
                                   "Defense": defense,
                                   "Goalies": goalies}
                    try:
                        from quick_sim import flatten_lineup
                        flatten_lineup(team.lineup)
                    except Exception:
                        pass
                    populated = True
        # Coach upgrade / invalid-slot scrub (GM lines untouched
        # beyond invalid slots inside scrub_team_lineup).
        scrub_team_lineup(team, injured_fill=injured_fill)
        return populated
    except Exception:
        return False


def ensure_all_teams_lines(teams, user_team=None):
    """ensure_team_lines_populated for every club; returns count filled.

    A human club (user_team, or any club a multiplayer client runs)
    never gets the tier-2 injured fill: an auto-dressed injured man
    blocks Continue and cannot be saved in Lines, so his slot stays
    empty for the GM.
    """
    filled = 0
    for team in (teams or []):
        try:
            _human = team is user_team or _human_managed(team)
            if ensure_team_lines_populated(
                    team, injured_fill=not _human):
                filled += 1
        except Exception:
            pass
    return filled


def trim_spc_to_limit(team, league=None):
    """AI backstop: release lowest-value org contracts down to 50 SPC.

    Trades/draft signings carry no SPC veto by design (enforced after
    the deal by auto-compliance), but ai_roster_compliance never did --
    clubs sat at 51. Releases go to the FA pool when a league is known;
    NHL-roster players are never released here (AHL/prospects only,
    lowest overall first, emergency fillers exempt). Returns count.
    """
    released = 0
    if _human_managed(team):
        return 0
    try:
        while spc_count(team) > SPC_LIMIT:
            cands = []
            for bucket in ("ahl_roster", "prospects"):
                for p in (getattr(team, bucket, None) or []):
                    if has_active_contract(p) and not is_emergency_filler(p):
                        cands.append((bucket, p))
            if not cands:
                break
            cands.sort(key=lambda bp: (_overall(bp[1]),
                                       int(getattr(getattr(
                                           bp[1], "contract", None),
                                           "salary", 0) or 0)))
            bucket, pick = cands[0]
            getattr(team, bucket).remove(pick)
            try:
                pick.team_name = None
            except Exception:
                pass
            if league is not None:
                fa = getattr(league, "free_agents", None)
                if fa is not None and pick not in fa:
                    fa.append(pick)
            released += 1
    except Exception:
        pass
    return released


def perceived_overall(p, team=None) -> float:
    """Overall as the deciding club perceives it: exact for its own
    players, scout-belief for everyone else (fog parity with the human).
    Roster decisions on external talent (FA/waiver) must read this, not
    the sealed true number. Never raises."""
    try:
        # Pass7 laneC perf: import machinery per call was pure overhead;
        # cache the identical function object after first resolve.
        fn = globals().get("_belief_overall_fail_closed")
        if fn is None:
            from scouting_profiles import belief_overall_fail_closed as fn
            globals()["_belief_overall_fail_closed"] = fn
        return float(fn(p, team=team))
    except Exception:
        # Fail closed + loud (pass-2 lane C): prior centre, never
        # sealed truth -- waiver/FA claim sorts read this.
        import logging
        logging.getLogger(__name__).exception(
            "perceived_overall belief failed for %s",
            getattr(p, "full_name", "?"))
        return 70.0


def _buried_charge(p) -> int:
    try:
        from salary_cap_system import minor_league_cap_charge
        return int(minor_league_cap_charge(p) or 0)
    except Exception:
        c = getattr(p, "contract", None)
        if c is None:
            return 0
        return max(0, _player_nhl_salary(p) - 1_225_000)


def promote_best_available(team, league=None, max_swaps=4, margin=3.0):
    """Daily merit promotion: the best available farm player surfaces.

    Root fix (2026-12-24 pool lane): recalls previously fired only on a
    dress shortfall (ensure_legal_lineup) or a weekly pipeline swap
    gated at readiness>=65 (~81 ovr), waiver-exempt age<=26 weakest,
    one candidate/week -- so AHL p90 reached 82-83 while NHL dressed18
    diluted to ~70. A real GM dresses his best 18+2 from the whole org:
    if the best available AHL player in a position group beats the
    worst active NHL player in that group by `margin`, swap them
    (worst-first demotion; waiver-eligible worst goes on the wire,
    where rivals can claim him, instead of blocking the recall).
    Open 23-man spots recall anyone at/above the group's worst.
    Own-org reads are exact (perceived == true for own players).
    Cap: incremental recall cost is salary minus buried charge (a
    buried one-way star costs only the burial exemption to recall);
    demotion relief is salary minus buried charge (0 while on the
    wire). A swap that would break the cap is skipped, never forced.
    SPC-neutral (both already under contract). Never raises.
    Returns list of (recalled, demoted_or_None) pairs."""
    swaps = []
    if _human_managed(team):  # PD-12/13: never merit-swap a human club
        return swaps
    try:
        roster = getattr(team, "roster", None)
        ahl = getattr(team, "ahl_roster", None)
        if roster is None or ahl is None:
            return swaps
        for _ in range(max(1, int(max_swaps))):
            headroom = _cap_headroom(team)
            farm = [p for p in _unique_players(ahl)
                    if is_available(p) and not is_emergency_filler(p)
                    and not _recall_block_reason(p)
                    and not (isinstance(getattr(p, "pipeline_state", None),
                                        dict)
                             and isinstance(
                                 p.pipeline_state.get("loan"), dict))]
            actives = [p for p in _unique_players(roster)
                       if has_active_contract(p)
                       and not is_emergency_filler(p)
                       and not getattr(p, "on_waivers", False)
                       and str(getattr(p, "ir_status", "None") or "None")
                       not in ("IR", "LTIR")]
            demotable = [p for p in actives
                         if not getattr(p, "is_injured", False)
                         and not bool(getattr(
                             getattr(p, "contract", None),
                             "no_movement_clause", False))
                         and not bool(getattr(p, "no_movement_clause",
                                              False))]
            # Grading a case is slow, so leave out anyone who would stay
            # down even with the best one.
            bar = {}
            for q in demotable:
                grp, ovr = _pos_group(q), _overall(q)
                bar[grp] = min(bar.get(grp, ovr), ovr)
            lift = min(0.0, margin - CALLUP_SWING)
            farm = [p for p in farm if _overall(p) - lift
                    >= bar.get(_pos_group(p), float("-inf"))]
            if not farm:
                break
            case = {id(p): callup_case(p, team) for p in farm}
            farm.sort(key=lambda p: -case[id(p)])
            moved = False
            for cand in farm:
                grp = _pos_group(cand)
                mates = sorted((q for q in demotable
                                if _pos_group(q) == grp),
                               key=_overall)
                open_spot = active_roster_count(team) < active_max(team)
                recall_cost = (_player_nhl_salary(cand)
                               - _buried_charge(cand))
                if open_spot and (not mates
                                  or _overall(cand) >= _overall(mates[0])):
                    if headroom is not None and recall_cost > headroom:
                        continue
                    if _move_to_nhl(team, cand, ahl):
                        swaps.append((cand, None))
                        moved = True
                        break
                    continue
                # Swap against the worst demotable mate the margin
                # clears; waiver-eligible mates go on the wire (needs
                # a league wire -- without one, try the next mate).
                for worst in mates:
                    if case[id(cand)] < _overall(worst) + margin:
                        break  # mates sorted worst-first; gap only shrinks
                    try:
                        from waiver_logic import is_waiver_eligible
                        needs_wire = bool(is_waiver_eligible(worst))
                    except Exception:
                        needs_wire = int(getattr(worst, "age", 0) or 0) >= 25
                    if needs_wire and league is None:
                        continue
                    relief = 0 if needs_wire else (
                        _player_nhl_salary(worst) - _buried_charge(worst))
                    if (headroom is not None
                            and recall_cost - relief > headroom):
                        continue
                    if needs_wire:
                        try:
                            import waiver_system as _ws
                            if not _ws.place_on_waivers(
                                    team, worst, league=league):
                                continue
                        except Exception:
                            continue
                    else:
                        if worst in roster:
                            roster.remove(worst)
                        if worst not in ahl:
                            ahl.append(worst)
                        try:
                            import ahl_system as _ahl
                            _ahl.stamp_ahl_assignment(worst)
                        except Exception:
                            pass
                    if _move_to_nhl(team, cand, ahl):
                        swaps.append((cand, worst))
                        moved = True
                    break
                if moved:
                    break
            if not moved:
                break
    except Exception:
        pass
    return swaps


def make_spc_room(team, league=None, incoming_ovr=0) -> bool:
    """Free one SPC slot for a clearly-better signing by releasing the
    lowest-value farm/prospect contract to the FA pool. The 50-SPC cap
    previously hard-blocked BPA/depth signings outright, so a club at
    50 contracts hoarded fringe deals while better FAs sat unsigned.
    Only releases when the victim is clearly below the incoming player
    (or the incoming player is a genuine NHL regular). Never raises."""
    if _human_managed(team):
        return False
    try:
        if spc_count(team) < SPC_LIMIT:
            return True
        cands = []
        for bucket in ("ahl_roster", "prospects"):
            for p in (getattr(team, bucket, None) or []):
                if has_active_contract(p) and not is_emergency_filler(p):
                    cands.append((bucket, p))
        if not cands:
            return False
        cands.sort(key=lambda bp: _overall(bp[1]))
        bucket, pick = cands[0]
        if _overall(pick) > float(incoming_ovr or 0) - 5 \
                and float(incoming_ovr or 0) < 75:
            return False
        getattr(team, bucket).remove(pick)
        try:
            pick.team_name = None
        except Exception:
            pass
        if league is not None:
            fa = getattr(league, "free_agents", None)
            if fa is not None and pick not in fa:
                fa.append(pick)
        return True
    except Exception:
        return False


# --- Daily tick ------------------------------------------------------------------
def daily_roster_tick(app):
    """Called from _process_daily_maintenance: Dec-1 stamping + filler
    auto-release. Never raises."""
    try:
        league = getattr(app, "league", None)
        if league is None:
            gm = getattr(app, "game_manager", None)
            league = getattr(gm, "league", None) if gm is not None else None
        if league is None:
            return
        apply_dec1_ineligibility(league, _current_date(app))
        for team in (getattr(league, "teams", None) or []):
            try:
                release_unneeded_fillers(team, league=league)
                # Stored lineups go stale daily (injuries/trades/demotions);
                # scrub so no club dresses an invalid slot tomorrow.
                # Ensure-populated also fills a completely empty
                # lineup (AI clubs post-fantasy-draft) -- idempotent.
                # Human clubs never get the injured fill (it trips their
                # own ineligible-dressed blocker; see ensure_all_teams_lines).
                ensure_team_lines_populated(
                    team, injured_fill=not _human_managed(team))
            except Exception:
                continue
    except Exception:
        pass


# --- AI compliance ---------------------------------------------------------------
def ai_roster_compliance(team, league=None, rng=None, allow_human=False,
                         allow_fa_signings=True):
    """Daily AI backstop, same rules as the user. Demote (two-ways /
    waiver-exempt first) down to 23; summon fillers when short; release
    unneeded fillers. Never raises; returns a dict of what it did.

    PD-12/13: human-managed clubs exempt unless allow_human (wizard
    caretaker). allow_fa_signings=False (Jul 1 rollover) keeps emergency
    cascade off FA market so no signing preempts human free agency."""
    done = {"demoted": 0, "summoned": 0, "released": 0, "spc_released": 0, "lineup_fixed": 0}
    if not allow_human and _human_managed(team):
        return done
    try:
        rng = rng or random  # career stream (rng_state.py)
        roster = getattr(team, "roster", None)
        ahl = getattr(team, "ahl_roster", None)
        if roster is None or ahl is None:
            return done
        # Over 23 because injured bodies still count active: stash
        # them on IR/LTIR first (they leave the 23 without leaving
        # the org) instead of demoting dressable players to make
        # room -- the v92 rollover shape (IR pileup + short club ->
        # dressable demoted -> fillers summoned for real players).
        camp = camp_rosters_open(getattr(league, "current_date", None))
        if active_roster_count(team) > active_max(team) and not camp:
            try:
                apply_ir_quick_fix(team)
            except Exception:
                pass
        # Over 23: paper down the worst demotable players first.
        while (active_roster_count(team) > active_max(team)
               and not camp):
            cands = [p for p in roster
                     if has_active_contract(p)
                     and not is_emergency_filler(p)
                     and not getattr(p, "on_waivers", False)
                     and not getattr(p, "is_injured", False)
                     and str(getattr(p, "ir_status", "None") or "None")
                     not in ("IR", "LTIR")
                     and not bool(getattr(p, "no_movement_clause", False))
                     and not bool(getattr(getattr(p, "contract", None),
                                          "no_movement_clause", False))]
            if not cands:
                break  # NMC-locked -- leave it; the gate only hits users
            def _key(p):
                # Worst player first (2026-12-24 pool lane): the old
                # two-way/cheapest-first order papered down ELC talent
                # regardless of overall -- retention anti-pattern that
                # buried the farm's best below fringe NHLers. Contract
                # type only breaks overall ties.
                try:
                    c = getattr(p, "contract", None)
                    two_way = 1 if bool(getattr(c, "two_way", False)) else 0
                    return (_overall(p), -two_way,
                            int(getattr(c, "salary", 0) or 0))
                except Exception:
                    return (0, 0, 0)
            cands.sort(key=_key)
            pick = None
            _sk_now, _go_now = _dressable_counts(team)
            for c in cands:
                # Never paper down a body his group needs to dress:
                # skater at/below 18 dressable or goalie at/below 2
                # stays, INCLUDING on an already-short club -- the
                # old guard skipped short clubs ("paper moves can't
                # make a short lineup shorter"), so a 16-skater club
                # over 23 active demoted dressable skaters to 14 and
                # summoned fillers for real NHLers (v92 rollover).
                # Surplus-group demotions (3rd goalie, 19th skater)
                # still free the slot. If every candidate is needed,
                # active stays over 23 until IR/healing frees it --
                # dressable beats paper-legal in July.
                try:
                    if _is_goalie(c):
                        if _go_now <= DRESSED_GOALIES_MIN:
                            continue
                    elif _sk_now <= DRESSED_SKATERS_MIN:
                        continue
                except Exception:
                    pass
                pick = c
                break
            if pick is None:
                break  # every demotable player is needed to dress
            try:
                import waiver_system as _ws
                if not _ws.demote_or_waive(team, pick, league=league):
                    break
                done["demoted"] += 1
            except Exception:
                break
        done["released"] = release_unneeded_fillers(team, league=league)
        if not can_dress_lineup(team):
            # Same emergency cascade as the user: IR, recalls, paper-rule
            # emergency recalls, waiver claims, FA signing, loan, and
            # fillers only for whatever remains. Guaranteed dressable.
            _rep = ensure_legal_lineup(
                team, league=league, rng=rng,
                allow_fa_signings=allow_fa_signings)
            done["recalled"] = len(_rep.get("recalled") or [])
            done["emergency_recalled"] = len(
                _rep.get("emergency_recalled") or [])
            done["signings"] = len(_rep.get("signings") or [])
            done["loans"] = len(_rep.get("loans") or [])
            done["summoned"] = len(_rep.get("summoned") or [])
            # Recalls/claims/loans in the cascade can supersede
            # fillers summoned earlier in this same pass (or left
            # from a prior one): release whatever is no longer
            # needed before scrub dresses them (filler_unneeded).
            done["released"] += release_unneeded_fillers(
                team, league=league)
        done["spc_released"] = trim_spc_to_limit(team, league=league)
        _lu, _fx = scrub_team_lineup(team)
        done["lineup_fixed"] = _fx
    except Exception:
        pass
    return done


def user_roster_compliance(team, league=None, app=None):
    """Daily user backstop, same rules as the AI: release emergency help
    no longer needed to dress a lineup, then cover any shortfall.
    With auto-recall on (the default) the recalls happen here. With it
    off, a hole the farm can legally fill is left for the recall picker
    via the dress_minimum blocker; one it cannot fill is covered here so
    the blocker cannot re-fire daily with no legal move. NO paper-down
    step -- demotions stay a human decision. Never raises."""
    done = {"summoned": 0, "released": 0, "lineup_fixed": 0}
    try:
        if league is None and app is not None:
            league = getattr(app, "league", None)
        done["released"] = release_unneeded_fillers(team, league=league)
        if not can_dress_lineup(team):
            sk_need, go_need = lineup_shortfall(team)
            coverable, _cands = recall_coverage(team, sk_need, go_need)
            if not coverable or auto_recall_enabled(app):
                _rep = ensure_legal_lineup(team, league=league, app=app)
                if app is not None:
                    _notify_emergency_cover(app, team, _rep)
                done["recalled"] = len(_rep.get("recalled") or [])
                done["emergency_recalled"] = len(
                    _rep.get("emergency_recalled") or [])
                done["signings"] = len(_rep.get("signings") or [])
                done["loans"] = len(_rep.get("loans") or [])
                done["summoned"] = len(_rep.get("summoned") or [])
        _lu, _fx = scrub_team_lineup(team)
        done["lineup_fixed"] = _fx
    except Exception:
        pass
    return done


def ai_can_sign_spc(team) -> bool:
    """Prevention for AI auto-sign paths: don't take a 51st contract."""
    try:
        return spc_count(team) < SPC_LIMIT
    except Exception:
        return True


# --- Native-line hooks preserved in Dec23-24 port (Lane B) ---
def trade_breaks_dress_minimum(team, outgoing, incoming=None):
    """Trade-specific dress-minimum policy (Fix A, 2026-10-14).

    The Oct-7 guard (would_break_dress_minimum) blocked EVERY
    roster-imbalanced deal, strangling the "roster player for futures"
    archetype (2,187 AI deals blocked vs 442 completed in one sim). The
    real Oct-7 bug was only ever goalies (AI trading away both of a
    club's goalies on day 1). Policy here:
      - GOALIES: hard block if post-deal available goalies < 2. A club
        literally cannot play without 2 goalies; no skater covers.
      - SKATERS: block only if post-deal skaters < 18 AND AHL backfill
        cannot cover the shortfall. Real clubs recall from the farm
        after a rental-for-picks deal; ensure_dressed_lineup_auto and
        the day gates handle the recall.
    would_break_dress_minimum is left untouched for its demotion/waiver
    callers. Returns (blocked: bool, reason: str).

    NOTE: `incoming` must contain only players who will actually join the
    club's NHL roster. Prospects stay prospects and AHLers stay AHLers
    (trade_engine._source_roster_type) -- a farm goalie must not satisfy
    the 2-goalie hard block. The execute_trade call site filters to
    NHL-tier incoming before calling.
    """
    try:
        out_ids = {id(p) for p in (outgoing or [])}
        sk = sum(1 for p in (getattr(team, "roster", None) or [])
                 if is_available(p) and not _is_goalie(p) and id(p) not in out_ids)
        go = sum(1 for p in (getattr(team, "roster", None) or [])
                 if is_available(p) and _is_goalie(p) and id(p) not in out_ids)
        # Incoming trade acquisitions dress for their new club (UI-BUG-04).
        for p in (incoming or []):
            if not is_available(p):
                continue
            if _is_goalie(p):
                go += 1
            else:
                sk += 1
        if go < DRESSED_GOALIES_MIN:
            return (True, f"only {go} goalie(s) would remain "
                          f"({DRESSED_GOALIES_MIN} required)")
        if sk < DRESSED_SKATERS_MIN:
            shortfall = DRESSED_SKATERS_MIN - sk
            backfill = [p for p in recall_candidates(
                team, need_skaters=shortfall) if not _is_goalie(p)]
            if len(backfill) < shortfall:
                return (True, f"only {sk} skaters would remain and the farm "
                              f"covers {len(backfill)}/{shortfall} "
                              f"({DRESSED_SKATERS_MIN} required)")
        return (False, "")
    except Exception:
        return (False, "")


def restore_dressed_lineup(team) -> dict:
    """Bring a club back to a dressable 18+2 after a roster move.
    Recalls real AHL players first, then summons emergency fillers for
    any remaining shortfall. Real recalls are capped at the 23-man
    active limit (Copilot PR #12 finding 2): recalling past it forces a
    needless paper-down -- possible waiver exposure -- at the next day
    gate. Fillers are exempt from the 23-man count, so they cover the
    rest cleanly. Goalies are recalled before skaters: a club literally
    cannot play without 2. No-op on a healthy lineup. Never raises.
    Returns {"recalled": n, "summoned": n}."""
    done = {"recalled": 0, "summoned": 0}
    try:
        if can_dress_lineup(team):
            return done
        sk_need, go_need = lineup_shortfall(team)
        try:
            room = max(0, active_max(team) - active_roster_count(team))
        except Exception:
            # Fail closed: if the 23-man count is unavailable, recall
            # nothing and let the count-exempt fillers cover the shortfall.
            room = 0
        go_r = min(go_need, room)
        sk_r = min(sk_need, max(0, room - go_r))
        done["recalled"] = len(recall_best_available(team, sk_r, go_r))
        if not can_dress_lineup(team):
            done["summoned"] = len(
                summon_emergency_fillers(team))
    except Exception:
        pass
    return done


def ai_crease_maintenance(team, league=None):
    """Emergency crease maintenance for AI clubs (Bot 1 Finding 3).

    If the NHL roster has fewer than 2 real (non-filler) goalies:
      1. Recall the best available goalie from the AHL.
      2. Else sign the best UFA goalie for one year at his asking price.
    Not called today; ensure_legal_lineup covers the crease. Never raises; returns the number of real goalies added.
    """
    added = 0
    try:
        roster = getattr(team, "roster", None)
        if roster is None or _human_managed(team):
            return 0
        from buyout_window import buyout_re_sign_banned
        from draft_generator import player_locked_by_draft
        club = getattr(team, "team_name", "")
        def _real_goalies():
            return [p for p in list(roster)
                    if _is_goalie(p) and not is_emergency_filler(p)
                    and has_active_contract(p)]
        while len(_real_goalies()) < 2:
            # 1. Best AHL goalie first (real transaction, cap-checked).
            _rec = recall_best_available(team, 0, 1)
            if _rec:
                added += len(_rec)
                continue
            # 2. Best UFA goalie on a 1-year league-minimum deal.
            _fa_pool = None
            try:
                if league is not None:
                    _fa_pool = list(getattr(league, "free_agents", None) or [])
            except Exception:
                _fa_pool = None
            if not _fa_pool:
                break
            _live_bids = live_ufa_consideration_ids(league)
            _cands = [p for p in _fa_pool
                      if _is_goalie(p) and not is_emergency_filler(p)
                      and not bool(getattr(p, "is_injured", False))
                      and not bool(getattr(p, "retired", False))
                      and getattr(p, "id", None) not in _live_bids
                      and can_sign_player(p)[0]
                      and not buyout_re_sign_banned(p, club, _career_date())
                      and not player_locked_by_draft(p)]
            if not _cands:
                break
            _cands.sort(key=lambda p: perceived_overall(p, team),
                        reverse=True)
            _fa = _cands[0]
            try:
                from salary_cap_system import league_minimum_salary as _lms
                _min_sal = int(_lms() or 775000)
            except Exception:
                _min_sal = 775000
            # Root-cause guards: don't sign into a cap violation or a
            # 51st SPC. A real GM checks both before offering a deal.
            # (Recall path above is already cap-checked.)
            try:
                if not ai_can_sign_spc(team):
                    break
            except Exception:
                pass
            try:
                from salary_cap_system import total_cap_charge as _tcc
                _cap = int(getattr(team, "salary_cap", 0) or 0)
                _cur = int(_tcc(team) or 0)
                # Leave a small buffer; LTIR relief complicates the true
                # ceiling, so stay conservative here.
                if _cap > 0 and _cur + _min_sal > _cap:
                    break
            except Exception:
                pass
            # Pay the ask curve, not the minimum: signing the best
            # FA goalie at league minimum was a star-for-minimum
            # hole (same class as the emergency-signing fix above).
            try:
                from salary_cap_system import base_ask_dollars as _bad
                from salary_cap_system import \
                    market_pricing_overall as _mpo_g
                _min_sal = max(_min_sal, int(_bad(
                    int(_mpo_g(_fa)),
                    int(getattr(_fa, "age", 27) or 27), position="G")))
                from salary_cap_system import total_cap_charge as _tcc2
                _cap2 = int(getattr(team, "salary_cap", 0) or 0)
                if _cap2 > 0 and int(_tcc2(team) or 0) + _min_sal > _cap2:
                    break
            except Exception:
                pass
            try:
                from game_classes import Contract as _Contract
            except Exception:
                break
            try:
                _fa.contract = _Contract(salary=_min_sal, years_remaining=1,
                                         two_way=False)
            except Exception:
                break
            try:
                _fa_pool_ref = getattr(league, "free_agents", None)
                if _fa_pool_ref is not None:
                    remove_player_identity(_fa_pool_ref, _fa)
            except Exception:
                pass
            try:
                team.add_player(_fa, "roster")
                added += 1
            except Exception:
                break
        return added
    except Exception:
        return added


def call_up_to_floor(draft, team, floor, cap) -> bool:
    """Fantasy draft, a person's own club under the floor: dress better
    paid men he drafted in place of cheaper ones, same position group,
    giving up as little ability as it takes. Nobody joins or leaves."""
    roster = getattr(team, "roster", None) or []
    for _ in range(23):
        need = floor - sum(draft._aav(p) for p in roster)
        if need <= 0:
            return True
        swaps = []
        for farm in (getattr(team, "ahl_roster", None) or [],
                     getattr(team, "prospects", None) or []):
            for up in farm:
                for down in roster:
                    gain = draft._aav(up) - draft._aav(down)
                    if 0 < gain <= need + cap - floor and \
                            draft._pos_group(up) == draft._pos_group(down):
                        lost = draft._overall(down) - draft._overall(up)
                        swaps.append(((gain < need,
                                       lost if gain >= need else -gain),
                                      len(swaps), farm, up, down))
        if not swaps:
            return False
        _key, _n, farm, up, down = min(swaps, key=lambda s: s[:2])
        farm[farm.index(up)] = down
        roster[roster.index(down)] = up
    return sum(draft._aav(p) for p in roster) >= floor


def trade_up_to_floor(draft, team, floor, cap, human) -> bool:
    """Fantasy draft, nobody left to sign: swap with clubs that can spare the payroll.

    Same position group both ways, neither a person's club nor one the
    swap would put under the floor; of the swaps that do it, the one
    closest in ability."""
    def payroll(club):
        return sum(draft._aav(p) for p in club.roster)
    for _ in range(23):
        need = floor - payroll(team)
        if need <= 0:
            return True
        swaps = []
        for other in draft.teams:
            if other is team or human(other):
                continue
            spare = payroll(other) - floor
            for theirs in other.roster:
                for ours in team.roster:
                    gain = draft._aav(theirs) - draft._aav(ours)
                    if 0 < gain <= min(spare, need + cap - floor) and \
                            draft._pos_group(theirs) == \
                            draft._pos_group(ours):
                        gap = abs(draft._overall(theirs)
                                  - draft._overall(ours))
                        # One that is enough, else the biggest step.
                        swaps.append(((gain < need,
                                       gap if gain >= need else -gain),
                                      len(swaps), other, theirs, ours))
        if not swaps:
            return False
        _key, _n, other, theirs, ours = min(swaps, key=lambda s: s[:2])
        other.roster[other.roster.index(theirs)] = ours
        team.roster[team.roster.index(ours)] = theirs
        theirs.team_name, ours.team_name = (team.team_name,
                                            other.team_name)
    return payroll(team) >= floor
