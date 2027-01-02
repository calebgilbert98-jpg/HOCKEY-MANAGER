# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host side of multiplayer. Staff, scouts, the press, the owner and talks with the room.

A mixin of game_manager_mp.MultiplayerMixin: self is the GameManager.
"""
import importlib
import logging

_log = logging.getLogger("puck_dynasty.mp")


class StaffHandlers:
    def _mp_assign_scout(self, params, team, manager):
        """Assign a scout to a region (scout_region_assignments, keyed by
        scout), or, with ``player_id``, to one player; ``cancel`` calls
        whoever watches that player home."""
        sid = str(params.get("scout_id", "") or "")
        pid = str(params.get("player_id", "") or "")
        if pid and params.get("cancel"):
            from scouting import assignments_for
            from scouting_window_helpers import cancel_scout_assignment
            player = next((p for p in assignments_for(self, team)
                           if str(getattr(p, "id", "")) == pid), None)
            return cancel_scout_assignment(self, player, team)
        region = params.get("region")
        scout = None
        try:
            import scouting as _sc
        except Exception:
            return False, "Scouting isn't available."
        for s in getattr(team, "staff", None) or []:
            if str(getattr(s, "id", "")) == sid and _sc.is_scout(s):
                scout = s
                break
        if scout is None:
            return False, "That scout isn't on your staff."
        if pid:
            from scouting_window_helpers import create_scout_assignment
            lg = self.league
            player = next(
                (p for group in (
                    getattr(lg, "draft_prospects", None),
                    getattr(lg, "draft_reentries", None),
                    getattr(lg, "free_agents", None),
                    *(getattr(t, attr, None) for t in lg.teams
                      for attr in ("roster", "ahl_roster", "prospects")))
                 for p in group or []
                 if str(getattr(p, "id", "")) == pid), None)
            return create_scout_assignment(self, player, scout, team)
        if region is not None:
            region = str(region).strip() or None
            if region and region not in _sc.ALL_SCOUT_REGIONS:
                return False, "That isn't a region your scouts cover."
        try:
            _sc.set_scout_region(
                getattr(self, "game_manager", self), scout, region)
        except Exception as e:
            return False, f"Assignment failed: {e}"
        name = getattr(scout, "name", getattr(scout, "full_name", "scout"))
        return True, (f"{name} assigned to {region}."
                      if region else f"{name} recalled from assignment.")

    def _mp_coach_checkin(self, params, team, manager):
        """Complete a quarterly coach check-in: same complete_checkin()
        the conversation UI calls -- trust deltas land on the canonical
        mandate history."""
        try:
            import coach_checkins as _cc
        except Exception:
            return False, "Coach check-ins aren't available."
        fields = params.get("fields", None)
        if not isinstance(fields, dict):
            return False, "Malformed check-in."
        # Plain-data only: notes/framing strings, no live objects.
        _clean = {}
        for k in ("notes", "expectation_framing", "room_framing",
                  "rookie_framing", "tactics_framing"):
            v = fields.get(k)
            if isinstance(v, str):
                _clean[k] = v[:2000]
            elif isinstance(v, list):
                _clean[k] = [str(x)[:500] for x in v[:50]]
        try:
            _entry = _cc.complete_checkin(
                team, _clean, apply_trust=True, per_beat_applied=True)
        except Exception as e:
            return False, f"Check-in failed: {e}"
        return True, "Check-in recorded."

    def _mp_fire_staff(self, params, team, manager):
        """Release a staffer back to the pool: mirrors release_staff()."""
        sid = str(params.get("staff_id", "") or "")
        staffer = None
        for s in getattr(team, "staff", None) or []:
            if str(getattr(s, "id", "")) == sid:
                staffer = s
                break
        if staffer is None:
            return False, "That staffer isn't on your club."
        # P15: same firing mechanic as release_staff -- severance +
        # trust shock, never free.
        try:
            from game_classes import process_staff_severance
            process_staff_severance(team, staffer)
        except Exception:
            _log.debug("suppressed in _mp_fire_staff", exc_info=True)
        try:
            team.staff.remove(staffer)
        except Exception:
            _log.debug("suppressed in _mp_fire_staff", exc_info=True)
        try:
            pool = getattr(getattr(self, "league", None),
                           "free_agent_staff", None)
            if pool is not None and staffer not in pool:
                pool.append(staffer)
        except Exception:
            _log.debug("suppressed in _mp_fire_staff", exc_info=True)
        try:
            import analytics_scouting as _as
            _as.refresh_analytics_quality(team)
        except Exception:
            _log.debug("suppressed in _mp_fire_staff", exc_info=True)
        name = getattr(staffer, "name",
                       getattr(staffer, "full_name", "staffer"))
        return True, f"Released {name}."

    def _mp_hire_staff(self, params, team, manager):
        """Hire staff: mirrors sign_free_agent_staff() but against the
        client's club. Resolves all three market sources (free agents,
        overseas coaches, rival AHL staff) and enforces the same approach
        rules and staff-budget gate as single-player."""
        sid = str(params.get("staff_id", "") or "")
        staffer = None
        source = None       # 'free_agent' | 'overseas' | 'ahl_poach'
        employer = None
        try:
            league = getattr(self, "league", None)
            for s in getattr(league, "free_agent_staff", None) or []:
                if str(getattr(s, "id", "")) == sid:
                    staffer, source = s, "free_agent"
                    break
            if staffer is None:
                for s in getattr(league, "overseas_staff", None) or []:
                    if str(getattr(s, "id", "")) == sid:
                        staffer, source = s, "overseas"
                        break
            if staffer is None:
                for t in getattr(league, "teams", None) or []:
                    if t is team:
                        continue
                    for s in getattr(t, "staff", None) or []:
                        if (str(getattr(s, "id", "")) == sid
                                and (getattr(s, "assignment", "nhl")
                                     or "nhl") == "ahl"):
                            staffer, source, employer = s, "ahl_poach", t
                            break
                    if staffer is not None:
                        break
        except Exception:
            _log.debug("suppressed in _mp_hire_staff", exc_info=True)
        if staffer is None:
            return False, "That staffer isn't available."
        # Approach rules (real rules): rival AHL coaches are only
        # approachable in the offseason; rival NHL staff never.
        if source != "free_agent":
            try:
                from game_classes import can_approach_staff as _approach
                ok, reason = _approach(
                    staffer, employer, team,
                    getattr(self, "current_date", None))
                if not ok:
                    return False, reason or "That staffer can't be approached."
            except Exception:
                _log.debug("suppressed in _mp_hire_staff", exc_info=True)
        try:
            salary = int(params.get("salary", 0))
            years = int(params.get("years", 0))
        except (TypeError, ValueError):
            return False, "Invalid contract terms."
        if salary <= 0 or not 1 <= years <= 5:
            return False, "Invalid contract terms."
        try:
            from game_classes import team_can_afford_staff as _mp_afford
            if not _mp_afford(team, salary):
                return False, ("That offer exceeds your club's available "
                                "staff budget.")
        except Exception:
            _log.debug("suppressed in _mp_hire_staff", exc_info=True)
        # SP parity: the staffer can decline the offer. Same acceptance
        # chance the staff view shows (offer vs market ask, club prestige,
        # GM stature) -- the roll happens BEFORE any mutation, exactly as
        # the SP view rolls before sign_free_agent_staff().
        try:
            import random as _r
            from game_classes import staff_market_ask as _sask, \
                to_100_scale as _t100
            _askv = _sask(staffer)
            _mult = salary / max(1, _askv)
            _rating = _t100(staffer.overall_rating)
            _prestige = getattr(team, 'prestige', 50)
            _base = (0.45 + (_mult - 1.0) * 1.4 + (_prestige - 50) / 400
                     - (_rating - 60) / 600)
            try:
                import reputation_system as _rs
                _base += _rs.gm_staff_accept_delta(team)
            except Exception:
                _log.debug("suppressed in _mp_hire_staff", exc_info=True)
            _chance = max(0.05, min(0.98, _base))
            if _r.random() >= _chance:
                return False, (
                    f"{getattr(staffer, 'full_name', 'Staffer')} declined "
                    f"your offer.")
        except Exception:
            _log.debug("suppressed in _mp_hire_staff", exc_info=True)
        # Item 9: land the hire through the staff-market gate (unique
        # chairs, budget bind, source removal). Acceptance rolled above.
        _asg = str(params.get("assignment", "nhl") or "nhl").lower()
        try:
            import staff_market as _sm_mp
            _ok, _msg = _sm_mp.hire_staff(
                getattr(self, "league", None), team, staffer, salary,
                years, assignment=_asg,
                current_date=getattr(self, "current_date", None),
                force_accept=True)
        except Exception:
            _ok, _msg = False, "Couldn't complete the hire."
        if not _ok:
            return False, _msg
        try:
            import analytics_scouting as _as
            _as.refresh_analytics_quality(team)
        except Exception:
            _log.debug("suppressed in _mp_hire_staff", exc_info=True)
        name = getattr(staffer, "name",
                       getattr(staffer, "full_name", "staffer"))
        return True, f"Hired {name} ({years}y, ${salary:,}/yr)."

    def _mp_fallout_answer(self, params, team, manager):
        """A remote GM answers a dispute inside their own club. The letter
        is the authorization, and it is spent before anything happens."""
        params = params or {}
        msg = self._mp_find_inbox_msg(team, params.get("message_id"))
        data = getattr(msg, "action_data", None) or {}
        if params.get("choice") not in (data.get("choices") or {}):
            return False, "that isn't one of the choices"
        msg = self._mp_claim_inbox_single(
            team, params.get("message_id"), "fallout")
        if msg is None:
            return False, "you have answered this"
        import fallouts
        return True, fallouts.answer_letter(self, team, msg,
                                            params["choice"])

    def _mp_media_fine_answer(self, params, team, manager):
        """A remote GM answers a league fine on their own club (appeal
        or accept). Host-authoritative: the host owns the fines ledger.
        The message is the authorization -- it must sit in the acting
        club's inbox, be a live media_fine_response and name this club;
        it is claimed before the answer runs, so a replay, a duplicate
        copy or a forged id changes nothing."""
        choice = str((params or {}).get("choice", "") or "")
        if choice not in ("appeal", "accept"):
            return False, "choice must be appeal or accept"
        msg = self._mp_find_inbox_msg(team, (params or {}).get(
            "message_id"))
        data = getattr(msg, "action_data", None) if msg else None
        if not isinstance(data, dict) or str(
                data.get("fine_team", "")) != str(
                getattr(team, "team_name", "") or ""):
            return False, "no fine for this club"
        msg = self._mp_claim_inbox_single(
            team, params.get("message_id"), "media_fine_response")
        if msg is None:
            return False, "this fine has been answered"
        import media_engine
        outcome = media_engine.resolve_fine_appeal(
            self, data, choice, acting_team=team)
        data["outcome"] = outcome
        msg.action_data = data
        for copy_msg in self._mp_inbox_copies(team, msg):
            try:
                cdata = getattr(copy_msg, "action_data", None) or {}
                if isinstance(cdata, dict):
                    cdata.update(responded=True, outcome=outcome,
                                 fine_amount=data.get("fine_amount"))
                    copy_msg.action_data = cdata
            except Exception:
                _log.debug("suppressed in _mp_media_fine_answer",
                           exc_info=True)
        return True, outcome

    def _mp_owner_meeting(self, params, team, manager):
        """Request an owner meeting: the room settles (morale +2) when
        patience is granted. The board roll only runs for the host's own
        club -- in MP the board is the host save's single shared board
        and client boards aren't advanced; clients get the team-scoped
        morale effect with honest messaging."""
        try:
            _is_host_team = team is getattr(self, "user_team", None)
        except Exception:
            _is_host_team = False
        if _is_host_team:
            try:
                board = self.career.board
                today = ""
                try:
                    today = self.current_date.isoformat()
                except Exception:
                    _log.debug("suppressed in _mp_owner_meeting", exc_info=True)
                granted, headline, body = board.request_patience(
                    today, team)
            except Exception as e:
                return False, f"Owner meeting failed: {e}"
        else:
            # PD-21 ruling 5: non-host clubs were granted +2 morale
            # on every call (verb farming). Same 120-day cooldown as
            # the host board's request_patience; stamp is serialized
            # per club so a host restart cannot reset it.
            import exploit_rulings_pd21 as _pd21
            _today = getattr(self, "current_date", None)
            _blocked = _pd21.owner_meeting_block_reason(team, _today)
            if _blocked:
                return False, _blocked
            _pd21.stamp_owner_meeting(team, _today)
            granted, headline = True, "The room settles"
            body = ("Your owner hears you out. (League boards are the "
                    "host's in multiplayer -- your club's morale still "
                    "responds to the meeting.)")
        if granted:
            try:
                import exploit_rulings_pd21 as _pd21
                for p in (getattr(team, "roster", None) or []):
                    m = getattr(p, "morale", 70) or 70
                    p.morale = min(100, m + _pd21.OWNER_MEETING_MORALE)
            except Exception:
                _log.debug("suppressed in _mp_owner_meeting", exc_info=True)
        return True, f"{headline}: {body}"

    def _mp_press_budget_spend(self, team, morale_delta=0, fan_delta=0):
        """Per-club per-game-day press budget. Answer count (18: a
        2-question pre-match presser plus a post-match bank) AND
        cumulative movement caps -- gross morale movement 10/day,
        gross fan movement 15/day -- so repeated answers cannot
        saturate the room or the fanbase in one day (lane C S2:
        10 crafted answers took both 50 -> 100). Returns
        (ok, allowed_morale_delta, allowed_fan_delta) with deltas
        clamped to the remaining budget."""
        _day = str(getattr(self, "current_date", "") or "")[:10]
        _counts = getattr(self, "_mp_press_counts", None)
        if not isinstance(_counts, dict):
            _counts = {}
            self._mp_press_counts = _counts
        for _k in [k for k in _counts if k[1] != _day]:
            del _counts[_k]
        _key = (str(getattr(team, "team_name", "")), _day)
        _st = _counts.setdefault(_key, [0, 0.0, 0.0])
        if _st[0] >= 18:
            return False, 0, 0
        _st[0] += 1
        def _allow(delta, used, cap):
            room = max(0.0, cap - used)
            allowed = max(-room, min(room, float(delta or 0)))
            return allowed, used + abs(allowed)
        _m, _st[1] = _allow(morale_delta, _st[1], 10.0)
        _f, _st[2] = _allow(fan_delta, _st[2], 15.0)
        return True, _m, _f

    def _mp_press_conference(self, params, team, manager):
        """Answer the press: the same cascade_on_press() the podium UI
        triggers -- stance maps straight onto the response choice.

        Second shape: {answers: [...], kind} for the inbox bundle pressers.
        Applies the same team-scoped effects (roster morale, fan sentiment)
        _career_apply_press_answers computes. The board effect is skipped:
        in MP the board is the host save's single shared board and client
        boards aren't advanced -- applying a client's presser to it would
        move the host's standing."""
        # Inbox-bundle answer branch.
        if isinstance(params.get("answers"), list):
            _answers = [a for a in (params.get("answers") or [])
                        if isinstance(a, dict)][:8]
            _kind = str(params.get("kind", "presser") or "presser")[:24]
            _mark_answered = None
            _presser_used = [None]  # host presser morale already applied
            # Host-verifiable one-shot: a presented message_id is the
            # inbox decision -- the HOST copy of the answer supplies
            # the effects, the question is answered once, and the
            # claim syncs to duplicate copies. A forged/spent/skipped
            # message (or a duplicate a sync divergence left pending)
            # is refused, never fallen through to params effects.
            # Answers with no message at all keep the legacy clamped
            # + daily-cap verb shape.
            _mid = str(params.get("message_id", "") or "")
            if _mid:
                if params.get("q_index") is None:
                    return False, "Malformed presser answer."
                _msg = self._mp_find_inbox_msg(team, _mid)
                if _msg is None \
                        or getattr(_msg, "action_done", False):
                    return False, "Already answered."
                _data = getattr(_msg, "action_data", None) or {}
                if not isinstance(_data, dict) \
                        or _data.get("presser_skipped"):
                    return False, "Already answered."
                _qs = _data.get("presser") or _data.get("questions") \
                    or []
                _ans_key = ("presser_answered"
                            if _data.get("presser") else "answered")
                _answered = _data.get(_ans_key) or []
                try:
                    _qi = int(params.get("q_index"))
                    _ai = int(params.get("ans_index", 0))
                except (TypeError, ValueError):
                    return False, "Malformed presser answer."
                if not (0 <= _qi < len(_qs)):
                    return False, "That presser question is gone."
                _copies = self._mp_inbox_copies(team, _msg)
                def _copy_spent(_copy):
                    _cdata = getattr(_copy, "action_data", None) or {}
                    if not isinstance(_cdata, dict):
                        return False
                    if _cdata.get("presser_skipped"):
                        return True
                    _cans = _cdata.get(_ans_key) or []
                    return _qi < len(_cans) and bool(_cans[_qi])
                if (_qi < len(_answered) and _answered[_qi]) \
                        or any(_copy_spent(c) for c in _copies):
                    return False, "Already answered."
                _host_answers = (_qs[_qi] or {}).get("answers") or []
                if not (0 <= _ai < len(_host_answers)):
                    return False, "Malformed presser answer."
                _answers = [_host_answers[_ai]]
                _presser_used[0] = \
                    _data.get("presser_morale_applied", 0) or 0
                def _mark_answered(_data=_data, _msg=_msg,
                                   _answered=_answered, _qi=_qi,
                                   _qs=_qs, _ans_key=_ans_key,
                                   _copies=_copies):
                    while len(_answered) < len(_qs):
                        _answered.append(False)
                    _answered[_qi] = True
                    _data[_ans_key] = _answered
                    _msg.action_data = _data
                    _all = len(_answered) >= len(_qs) \
                        and all(_answered)
                    if _ans_key == "answered" and _all:
                        _msg.action_done = True
                    for _copy in _copies:
                        try:
                            _cdata = getattr(_copy, "action_data",
                                             None) or {}
                            if not isinstance(_cdata, dict):
                                continue
                            _cans = list(_cdata.get(_ans_key) or [])
                            while len(_cans) < len(_qs):
                                _cans.append(False)
                            _cans[_qi] = True
                            _cdata[_ans_key] = _cans
                            _copy.action_data = _cdata
                            if _ans_key == "answered" and _all:
                                _copy.action_done = True
                        except Exception:
                            _log.debug(
                                "suppressed in _mp_press_conference",
                                exc_info=True)
            def _clamp_effect(a, k):
                try:
                    return max(-2, min(2, int(a.get(k, 0) or 0)))
                except (TypeError, ValueError):
                    return 0
            _tm = sum(_clamp_effect(a, "morale_effect") for a in _answers)
            _tf = sum(_clamp_effect(a, "fan_effect") for a in _answers)
            # Same scale as SP: answers are +-1 each and the whole
            # presser caps at +-3 total (was flat +-5 per question).
            _morale_delta = max(-3, min(3, _tm))
            if _presser_used[0] is not None:
                _used = max(-3, min(3, _presser_used[0]))
                _morale_delta = max(-3, min(3, _used + _morale_delta)) \
                    - _used
            _ok_budget, _morale_delta, _fan_delta = \
                self._mp_press_budget_spend(
                    team, morale_delta=_morale_delta,
                    fan_delta=_tf * 2.5)
            if not _ok_budget:
                return False, "The press has had enough for today."
            from reputation_system import press_lift
            _morale_delta = press_lift(team, _morale_delta)
            if _mark_answered is not None:
                _mark_answered()
                try:
                    _msg.action_data["presser_morale_applied"] = \
                        (_presser_used[0] or 0) + _morale_delta
                except Exception:
                    _log.debug("suppressed in _mp_press_conference",
                               exc_info=True)
            try:
                if _morale_delta:
                    for p in (getattr(team, "roster", None) or []):
                        m = getattr(p, "morale", 70) or 70
                        p.morale = max(1, min(100, m + _morale_delta))
                if _fan_delta:
                    from fan_sentiment import nudge_fan_sentiment
                    nudge_fan_sentiment(
                        team, _fan_delta,
                        reason=f"presser ({_kind}): {_tf:+d}",
                        current_date=getattr(self, "current_date", None))
                _summary = (f"{_kind}: " + "; ".join(
                    str(a.get("label", "")) for a in _answers))
                try:
                    _car = getattr(self, "career", None)
                    _ph = getattr(_car, "press_history", None)
                    if isinstance(_ph, list):
                        _ph.append({
                            "date": getattr(
                                getattr(self, "current_date", None),
                                "isoformat", lambda: "")(),
                            "type": _kind,
                            "summary": f"[{team.team_name}] {_summary}"})
                except Exception:
                    _log.debug("suppressed in _mp_press_conference", exc_info=True)
            except Exception as e:
                return False, f"Press conference failed: {e}"
            return True, f"Presser answered ({_kind})."
        try:
            _dr = importlib.import_module("dressing_room")
        except Exception:
            return False, "Dressing room isn't available."
        _ok_budget, _m_room, _f_room = self._mp_press_budget_spend(
            team, morale_delta=3)
        if not _ok_budget or _m_room < 3:
            return False, "The press has had enough for today."
        stance = str(params.get("stance", "professional")
                     or "professional").lower()
        valid = ("confident", "supportive", "professional", "diplomatic",
                 "critical", "dismissive", "controversial")
        if stance not in valid:
            return False, f"Stance must be one of: {', '.join(valid)}."
        topic = str(params.get("topic", "") or "")
        target = str(params.get("player", "") or "")
        event = {"topic": topic}
        if target:
            event["player"] = target
        try:
            lines = _dr.cascade_on_press(team, event, stance)
        except Exception as e:
            return False, f"Press conference failed: {e}"
        head = lines[0] if lines else "The room absorbs it."
        return True, f"Press conference held ({stance}). {head}"

    def _mp_staff_renew(self, params, team, manager):
        """Re-sign an expired staffer (years 1/2/3) or let him walk.

        One-shot per offer, claim-before-effect (SP parity): the
        canonical staff_renewal message in the acting club's inbox is
        the authorization. The old handler never read it -- a forged
        or absent message_id executed against any pending offer,
        years=99 walked the staffer while reporting "re-signed", an
        unnamed staffer polluted decided and could mark the message
        done, and a flip through a duplicate copy rewrote the
        recorded decision after the effect."""
        import staff_renewals as _sr
        sid = str(params.get("staff_id", "") or "")
        years = params.get("years", None)
        if years is not None:
            if isinstance(years, bool):
                return False, "Renewal term must be 1, 2 or 3 years."
            try:
                years = int(years)
            except (TypeError, ValueError):
                return False, "Renewal term must be 1, 2 or 3 years."
            if years not in (1, 2, 3):
                return False, "Renewal term must be 1, 2 or 3 years."
        # Ownership: the staffer must belong to the acting club.
        staffer = next(
            (s for s in (getattr(team, "staff", None) or [])
             if str(getattr(s, "id", "")) == sid), None)
        if staffer is None:
            return False, "That staffer isn't on your club."
        # Claim before any effect (decided persisted + duplicate
        # copies synced/retired with it).
        if self._mp_claim_inbox_card(
                team, params.get("message_id", ""), "staff_renewal",
                sid, years, items_key="offers",
                id_key="staff_id") is None:
            return False, "That renewal decision was already made."
        try:
            ok, lines = _sr.apply_renewal_decision(
                self.league, sid, years)
        except Exception as e:
            return False, f"Renewal failed: {e}"
        if not ok:
            return False, "Renewal failed."
        for _ln in lines or []:
            try:
                _emo = "✍️ " if years else "🚶 "
                self.add_news(_emo + str(_ln))
            except Exception:
                _log.debug("suppressed in _mp_staff_renew", exc_info=True)
        # An over-budget re-sign walks instead (staff_market bind in
        # the primitive); report what actually happened.
        _stayed = staffer in (getattr(team, "staff", None) or [])
        return (True, "Staffer re-signed." if _stayed else
                "Staffer walks to the pool.")

    def _mp_team_talk(self, params, team, manager):
        """Deliver a team talk: the same give_talk() the coach's whiteboard
        uses -- same tones, same momentum queue, same outcome tiers.

        Two shapes: tone-based {tone, situation, speaker, ...} (dressing
        room whiteboard) and option-based {option: {...}, context: {...}}
        (manager-hub / inbox bundle talks via mc.apply_team_talk).

        An option talk carrying a message_id is the inbox bundle
        decision: one-shot, claim-before-effect against the acting
        club's canonical bundle (talk_chosen persisted + synced to
        duplicate copies, option/context read from the host copy).
        A presented message that is missing/spent/unnamed never
        falls through to the manager-hub verb shape; option without
        a message is that verb (clamped + speech-fatigue bounded)."""
        # Option-based branch (manager hub + inbox bundle).
        if isinstance(params.get("option"), dict):
            try:
                import manager_career as _mc
            except Exception:
                return False, "Dressing room isn't available."
            _opt = dict(params.get("option") or {})
            _ctx = dict(params.get("talk_context") or {})
            _mid = str(params.get("message_id", "") or "")
            if _mid:
                _msg = self._mp_find_inbox_msg(team, _mid)
                _data = getattr(_msg, "action_data", None) or {}
                if _msg is None or not isinstance(_data, dict) \
                        or getattr(_msg, "action_done", False):
                    return False, "That team talk was already given."
                _talks = _data.get("talk_options") or []
                try:
                    _oi = int(params.get("opt_index"))
                except (TypeError, ValueError):
                    return False, "Malformed team talk."
                if not 0 <= _oi < len(_talks) \
                        or not isinstance(_talks[_oi], dict):
                    return False, "That team talk is gone."
                _copies = self._mp_inbox_copies(team, _msg)
                if _data.get("talk_chosen") is not None or any(
                        (getattr(c, "action_data", None) or {}).get(
                            "talk_chosen") is not None
                        for c in _copies
                        if isinstance(getattr(c, "action_data", None),
                                      dict)):
                    return False, "That team talk was already given."
                # Claim before any effect, duplicates with it; the
                # host copy supplies the option and context.
                _data["talk_chosen"] = _oi
                _msg.action_data = _data
                for _copy in _copies:
                    try:
                        _cdata = getattr(_copy, "action_data",
                                         None) or {}
                        if isinstance(_cdata, dict) \
                                and _cdata.get("talk_chosen") is None:
                            _cdata["talk_chosen"] = _oi
                            _copy.action_data = _cdata
                    except Exception:
                        _log.debug("suppressed in _mp_team_talk",
                                   exc_info=True)
                _opt = dict(_talks[_oi])
                _ctx = dict(_data.get("talk_context") or {})
            # Sanity bounds (PD-21 ruling 5): clamp to the SP catalog
            # ranges (TEAM_TALK_OPTIONS morale -2..2, boost
            # 1.00..1.05). The old -5..5 / 0.5..2.0 bounds let a
            # crafted verb grant +35 morale (apply multiplies by 5).
            # Speech fatigue is dated by the HOST clock: a client-
            # supplied talk_context.today spaced >7 days apart
            # defeated fatigue entirely.
            import exploit_rulings_pd21 as _pd21
            _host_today = getattr(self, "current_date", None)
            if _host_today is not None:
                _ctx["today"] = _host_today
            _ctx["seed"] = getattr(self, "rng_seed", None)
            try:
                _opt["boost"] = max(_pd21.TEAM_TALK_BOOST_MIN,
                                    min(_pd21.TEAM_TALK_BOOST_MAX,
                                        float(_opt.get("boost", 1.0))))
            except (TypeError, ValueError):
                _opt["boost"] = 1.0
            try:
                _opt["morale"] = max(_pd21.TEAM_TALK_MORALE_MIN,
                                     min(_pd21.TEAM_TALK_MORALE_MAX,
                                         int(_opt.get("morale", 0))))
            except (TypeError, ValueError):
                _opt["morale"] = 0
            if _opt.get("fit") not in ("good", "risky", "neutral"):
                _opt["fit"] = "neutral"
            try:
                reaction, boost = _mc.apply_team_talk(team, _opt, _ctx)
            except Exception as e:
                return False, f"Team talk failed: {e}"
            return True, str(reaction or "The room heard you.")
        try:
            _dr = importlib.import_module("dressing_room")
        except Exception:
            return False, "Dressing room isn't available."
        tone = str(params.get("tone", "calm") or "calm").lower()
        if tone not in ("calm", "fired-up", "cautious"):
            return False, "Tone must be calm, fired-up or cautious."
        situation = str(params.get("situation", "pregame") or "pregame")
        if situation not in ("pregame", "intermission"):
            situation = "pregame"
        speaker = str(params.get("speaker", "coach") or "coach")
        if speaker not in ("coach", "captain"):
            speaker = "coach"
        score_state = str(params.get("score_state", "tied") or "tied")
        if score_state not in ("leading", "trailing", "tied"):
            score_state = "tied"
        # What the room knows is the host's to say, not the client's.
        rival, streak = self._mp_talk_context(team)
        try:
            out = _dr.give_talk(
                team, tone,
                {"situation": situation, "score_state": score_state,
                 "rival": rival, "streak": streak},
                speaker, day_key=str(getattr(self, "current_date", ""))[:10])
        except Exception as e:
            return False, f"Team talk failed: {e}"
        if out.get("repeat"):
            return False, "The room has already had its talk."
        tier = out.get("outcome", "steady")
        return True, f"Team talk delivered ({tone}, {tier})."

    def _mp_talk_context(self, team):
        """(is tonight's opponent a rival, this club's winning run)."""
        streak = int(getattr(team, "win_streak", 0) or 0)
        league = getattr(self, "league", None)
        today = getattr(self, "current_date", None)
        for game in getattr(league, "schedule", None) or []:
            if not isinstance(game, dict) or game.get("date") != today:
                continue
            clubs = (game.get("home_team"), game.get("away_team"))
            if any(club is team for club in clubs):
                from reputation_system import rivalry_between
                return bool(rivalry_between(
                    getattr(league, "rivalries", None) or [], *clubs)), streak
        return False, streak

    def _mp_head_coach(self, team):
        try:
            for stf in getattr(team, "staff", []) or []:
                if "Head Coach" in str(getattr(getattr(stf, "role", None), "value", "")):
                    return stf
        except Exception:
            _log.debug("suppressed in _mp_head_coach", exc_info=True)
        return None
