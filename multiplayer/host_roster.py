# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host side of multiplayer. Lines, tactics, practice, waivers, the farm, injured reserve and captains.

A mixin of game_manager_mp.MultiplayerMixin: self is the GameManager.
"""
import importlib
import logging

_log = logging.getLogger("puck_dynasty.mp")


def _player_needs_waivers(player):
    """Waiver eligibility, shared by the single- and multi-player demotion
    paths. Delegates to the CBA exemption table
    (waiver_logic.is_waiver_eligible): the old legacy rule here
    (25+ or 160+ NHL games) let MP clubs quietly demote players the
    single-player game exposes on the wire -- e.g. signed at 24,
    2 pro seasons / 60 games, age 24. Never raises.
    Also importable from game_manager_mp and game_manager."""
    try:
        from waiver_logic import is_waiver_eligible
        return bool(is_waiver_eligible(player))
    except Exception:
        _log.debug("waiver-eligibility probe failed; assuming waivers",
                   exc_info=True)
        return True


class RosterHandlers:
    def _mp_apply_waiver_exposure(self, team, player):
        """The actual wire exposure (runs after any NMC consent)."""
        try:
            player.on_waivers = True
            player.waiver_days = 2
            player.waiver_placed_by_human = True
            _wl = getattr(self, "waiver_list", None)
            if isinstance(_wl, list) and player not in _wl:
                _wl.append(player)
            self.add_news(f"{player.full_name} placed on waivers "
                          f"by {team.team_name}.")
        except Exception as e:
            return False, f"Waiver placement failed: {e}"
        return True, (f"{player.full_name} placed on waivers -- exposed "
                      f"for 2 days.")

    def _mp_set_jersey(self, params, team, manager):
        """Give one of the club's players another number."""
        from immortality import jersey_number_ok
        player = self._mp_team_player(team, params.get("player_id", "") or "")
        if player is None:
            return False, "That player isn't on your club."
        ok, reason = jersey_number_ok(team, player, params.get("number"))
        if not ok:
            return False, reason
        player.jersey_number = int(params["number"])
        return True, f"{player.full_name} now wears {player.jersey_number}."

    def _mp_set_weekly_practice(self, params, team, manager):
        """The club's standing weekly practice plan."""
        from dressing_room import set_practice_plan
        try:
            set_practice_plan(team, params.get("focus"),
                              params.get("intensity"),
                              params.get("bag_skate"))
        except (ValueError, TypeError):
            return False, "That isn't a practice the club can run."
        return True, "Weekly practice plan set."

    def _mp_buyout_player(self, params, team, manager):
        """Buy out a contract through buyout_window.execute_buyout --
        the single mutation every path uses (dead-cap schedule +
        1-year re-signing ban). Calendar-gated to June 15-30, with
        one exception mirroring single-player: resolving the June
        buyout-window inbox message after July 1, where the message
        itself is the authorization (verified host-side against the
        acting club's canonical inbox).

        Inbox shape (message_id present) is one-shot per card,
        claim-before-effect (SP parity): buyout=False is the Keep
        decision and claims decided=False with no effect -- the old
        handler had no Keep concept at all, so a client's Keep was
        routed here and bought the player out, a duplicate copy
        (decided only ever marked on the named copy, after the
        effect) could stack a second dead-cap schedule, and an
        action_done message whose decided lacked the player still
        authorized. A presented message that does not claim never
        falls through to the June window. No message_id is the
        direct June-window verb (finances screen), not a decision."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        # Note: no NMC check here -- matches single-player, where buyouts
        # don't require the player's consent (only waivers/assignment do).
        league = getattr(self, "league", None)
        try:
            from buyout_math import first_season
            season = first_season(
                getattr(league, "season_year", 2026) or 2026,
                getattr(self, "current_date", None))
        except Exception:
            season = 2026
        _mid = str(params.get("message_id", "") or "")
        # Legacy clients routed Keep and Buy identically (no flag);
        # absent flag keeps the old Buy meaning, explicit False is
        # the Keep decision new clients send.
        _buyout = params.get("buyout", True)
        _buyout = True if _buyout is None else bool(_buyout)
        if _mid:
            _msg = self._mp_claim_inbox_card(
                team, _mid, "buyout_window",
                getattr(player, "id", None), _buyout)
            if _msg is None:
                return False, "That buyout decision was already made."
            if not _buyout:
                return True, f"Kept {player.full_name}."
            _data = getattr(_msg, "action_data", None) or {}
            try:
                season = int(_data.get("season_year") or season)
            except Exception:
                _log.debug("bad season on a buyout card", exc_info=True)
        elif not _buyout:
            return False, "Keeping a player needs the buyout message."
        else:
            try:
                import transaction_windows as _tw_mp
                _ok_win, _why_win = _tw_mp.check_window(
                    "buyout", getattr(self, "current_date", None))
            except Exception:
                _ok_win, _why_win = False, "Buyout window unavailable."
            if not _ok_win:
                return False, _why_win
        try:
            from buyout_window import execute_buyout as _exec_buyout
            _total, annual, byears, rows = _exec_buyout(
                league, team, player, season_year=season,
                today=getattr(self, "current_date", None))
        except Exception as e:
            return False, f"Buyout failed: {e}"
        annual = int(annual or 0)
        byears = int(byears or 0)
        if not rows:
            return False, "Buyout schedule came back empty."
        # execute_buyout stamps the ban from league.current_date when
        # present, else July 1 of the buyout season; pin it to the
        # real game date so the 1-year ban is exact.
        try:
            _today = getattr(self, "current_date", None)
            if _today is not None and hasattr(_today, "isoformat"):
                import datetime as _dt_mp
                _d = _today.date() if hasattr(_today, "date") else _today
                player.buyout_ban_team = str(
                    getattr(team, "team_name", "") or "")
                player.buyout_ban_until = _d + _dt_mp.timedelta(days=365)
        except Exception:
            _log.debug("suppressed in _mp_buyout_player", exc_info=True)
        try:
            fa_pool = self.free_agents
            if fa_pool is None:
                fa_pool = []
            if player not in fa_pool:
                fa_pool.append(player)
        except Exception:
            _log.debug("suppressed in _mp_buyout_player", exc_info=True)
        try:
            self.add_news(
                f"{player.full_name} bought out by {team.team_name} "
                f"(dead cap ${annual:,}/yr x {byears}).")
        except Exception:
            _log.debug("suppressed in _mp_buyout_player", exc_info=True)
        return True, (f"Bought out {player.full_name} "
                      f"(dead cap ${annual:,}/yr x {byears}y).")

    def _mp_call_up(self, params, team, manager):
        """Recall from the AHL: mirrors the waivers-view claim checks."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        if player not in (getattr(team, "ahl_roster", None) or []):
            return False, "That player isn't in the minors."
        if len(getattr(team, "roster", []) or []) >= 23:
            return False, "Roster is full (23)."
        ok, why = self._recall_to_nhl(team, player)
        if not ok:
            return False, why
        try:
            self.add_news(f"{player.full_name} recalled by {team.team_name}.")
        except Exception:
            _log.debug("suppressed in _mp_call_up", exc_info=True)
        return True, f"Recalled {player.full_name}."

    def _mp_cap_room(self, team):
        # Day-gate headroom: buried/dead spent, LTIR relief honored,
        # fillers exempt, negative when over. The old live-cap minus
        # total-charge read ignored LTIR (blocked legal moves) and
        # clamped over-cap clubs to 0.
        try:
            from salary_cap_system import cap_headroom as _hr
            return int(_hr(team))
        except Exception:
            return 0

    def _mp_claim_waivers(self, params, team, manager):
        """Claim off waivers: queue the claim exactly like the SP wire tab.

        The claim is NOT granted instantly -- it is processed at noon in
        waiver priority order by process_waivers(), so a higher-priority
        club (human or AI) that also wants him gets him first. Pending
        claims are tracked per team (mp_claim_teams) so every human GM's
        claim is independent.
        """
        pid = str(params.get("player_id", "") or "")
        player = None
        try:
            for p in self.waiver_list or []:
                if str(getattr(p, "id", "")) == pid:
                    player = p
                    break
        except Exception:
            _log.debug("suppressed in _mp_claim_waivers", exc_info=True)
        if player is None:
            return False, "That player isn't on waivers."
        if getattr(player, "team_name", "") == team.team_name:
            return False, "You can't claim your own player."
        if bool(getattr(player, "is_injured", False)) or str(
                getattr(player, "ir_status", "None") or "None") \
                in ("IR", "LTIR"):
            return False, "Injured players cannot be claimed off waivers."
        if len(getattr(team, "roster", []) or []) >= 23:
            return False, "Roster is full (23)."
        try:
            from salary_cap_system import player_aav as _paav_cl
            salary = int(_paav_cl(player) or 0)
        except Exception:
            salary = int(getattr(getattr(player, "contract", None),
                                 "salary", 0) or 0)
        if salary > self._mp_cap_room(team):
            return False, "Not enough cap space to claim him."
        pending = getattr(player, "mp_claim_teams", None)
        if not isinstance(pending, list):
            pending = []
            try:
                player.mp_claim_teams = pending
            except Exception:
                _log.debug("suppressed in _mp_claim_waivers", exc_info=True)
        if team.team_name in pending:
            return False, (f"You already have a pending claim on "
                           f"{player.full_name}.")
        pending.append(team.team_name)
        try:
            self.add_news(
                f"{team.team_name} submitted a waiver claim for "
                f"{player.full_name}.")
        except Exception:
            _log.debug("suppressed in _mp_claim_waivers", exc_info=True)
        return True, (f"Claim submitted for {player.full_name} -- processed "
                      f"at noon in waiver priority order.")

    def _mp_demote_player(self, team, player):
        """The actual demotion (runs after any NMC consent).

        Mirrors the single-player rulebook exactly: waiver-exempt
        players (CBA exemption table) are assigned quietly
        to the AHL; everyone else must clear the wire. The client's word
        is never trusted -- eligibility is computed host-side.
        """
        if bool(getattr(player, "is_injured", False)) or str(
                getattr(player, "ir_status", "None") or "None") \
                in ("IR", "LTIR"):
            return False, (f"{player.full_name} is injured/on IR -- "
                           f"assignment blocked.")
        # R1 (roster limits): same dressed-minimum rule as single-player.
        try:
            import roster_limits as _rl
            if _rl.would_break_dress_minimum(team, [player]):
                return False, ("Demoting him would leave the club unable to "
                               "dress a legal lineup (18 skaters + 2 "
                               "goalies).")
        except Exception:
            _log.debug("suppressed in _mp_demote_player", exc_info=True)
        try:
            _needs = _player_needs_waivers(player)
        except Exception:
            _needs = True
        # PD-21 claim-and-bury: a claimed player (even waiver-exempt)
        # burying within 30 days goes through re-waivers, not quietly.
        if not _needs:
            try:
                import exploit_rulings_pd21 as _pd21_mp
                if _pd21_mp.claim_bury_block_reason(
                        player, getattr(team, "team_name", ""),
                        getattr(self, "current_date", None)):
                    _needs = True
            except Exception:
                _log.debug("PD-21 claim-bury probe failed in "
                           "_mp_demote_player", exc_info=True)
        if not _needs:
            # Exempt: quiet demotion, same as single-player.
            try:
                (getattr(team, "roster", None) or []).remove(player)
            except Exception:
                _log.debug("suppressed in _mp_demote_player", exc_info=True)
            try:
                _ahl = getattr(team, "ahl_roster", None)
                if _ahl is None:
                    _ahl = []
                    try:
                        team.ahl_roster = _ahl
                    except Exception:
                        _log.debug("suppressed in _mp_demote_player", exc_info=True)
                if player not in _ahl:
                    _ahl.append(player)
            except Exception:
                _log.debug("suppressed in _mp_demote_player", exc_info=True)
            # New-CBA paper-transaction rule: he must play an AHL game
            # before he can be recalled.
            try:
                import ahl_system as _ahl_stamp_mp
                _ahl_stamp_mp.stamp_ahl_assignment(player)
            except Exception:
                _log.debug("suppressed in _mp_demote_player", exc_info=True)
            # Audition over -- the next call-up starts a fresh one.
            try:
                player.nhl_audition = None
            except Exception:
                _log.debug("suppressed in _mp_demote_player", exc_info=True)
            try:
                self.add_news(f"{player.full_name} assigned to the AHL by "
                              f"{team.team_name}.")
            except Exception:
                _log.debug("suppressed in _mp_demote_player", exc_info=True)
            return True, (f"{player.full_name} assigned to the AHL "
                          f"(waiver-exempt).")
        player.on_waivers = True
        player.waiver_days = 2
        player.waiver_placed_by_human = True
        try:
            if player not in self.waiver_list:
                self.waiver_list.append(player)
        except Exception:
            _log.debug("suppressed in _mp_demote_player", exc_info=True)
        try:
            self.add_news(f"{player.full_name} placed on waivers by "
                          f"{team.team_name}.")
        except Exception:
            _log.debug("suppressed in _mp_demote_player", exc_info=True)
        return True, f"{player.full_name} placed on waivers."

    def _mp_emergency_fill(self, params, team, manager):
        """Summon emergency fill-ins: the host computes the shortfall on
        canonical state and assigns league fillers (same as SP)."""
        try:
            import roster_limits as _rl
        except Exception:
            return False, "Roster limits aren't available."
        try:
            sk, go = _rl.lineup_shortfall(team)
        except Exception:
            sk, go = 0, 0
        if sk <= 0 and go <= 0:
            return True, "No fill-ins needed -- you can dress a legal lineup."
        try:
            summoned = _rl.summon_emergency_fillers(team)
        except Exception as e:
            return False, f"Summon failed: {e}"
        n = len(summoned or [])
        return True, (f"League office assigned {n} emergency fill-in(s) "
                      f"so you can ice a legal lineup.")

    def _mp_place_on_waivers(self, params, team, manager):
        """Expose a player to the waiver wire: mirrors
        WaiversView._place_on_waivers_after_consent (2-day window, claimed
        at noon in priority order). An NMC blocks exposure without the
        player's consent -- the host asks via NTC_WAIVER_REQUEST
        (context="waivers"), exactly like send_to_minors. The client's
        word is never trusted."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        if getattr(player, "on_waivers", False):
            return False, f"{player.full_name} is already on waivers."
        if bool(getattr(player, "is_injured", False)) or str(
                getattr(player, "ir_status", "None") or "None") \
                in ("IR", "LTIR"):
            return False, (f"{player.full_name} is injured/on IR -- "
                           f"injured players cannot be placed on waivers.")
        # Waiver window, same as single-player (transaction_windows.py).
        try:
            import transaction_windows as _tw
            _ok, _why = _tw.check_window(
                "waiver_place", getattr(self, "current_date", None))
            if not _ok:
                return False, f"Waivers are closed ({_why})."
        except Exception:
            _log.debug("suppressed in _mp_place_on_waivers", exc_info=True)
        try:
            import trade_engine as te
            kind, _detail = te.clause_of(player) or (None, "")
        except Exception:
            kind = None
        if kind == "NMC":
            return self._mp_begin_consent_flow(team, player, manager,
                                              kind="expose")
        return self._mp_apply_waiver_exposure(team, player)

    def _mp_practice_session(self, params, team, manager):
        """Run one practice session: the same engine call the SP practice
        center makes -- can_practice gate, then execute_practice against
        the canonical player (skill gain + fatigue land on real state)."""
        try:
            PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
            PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
            PracticeIntensity = importlib.import_module("enhanced_practice_system").PracticeIntensity
        except Exception:
            return False, "Practice system isn't available."
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        try:
            ptype = PracticeType(str(params.get("practice_type", "")))
        except Exception:
            return False, "Unknown practice type."
        try:
            intensity = PracticeIntensity(str(params.get("intensity", "")))
        except Exception:
            return False, "Unknown intensity."
        try:
            duration = int(params.get("duration", 60))
        except (TypeError, ValueError):
            duration = 60
        duration = max(15, min(180, duration))
        _gate_ok, _gate_why = self._practice_gate(player)
        if not _gate_ok:
            return False, _gate_why
        engine = PracticeEngine()
        try:
            can, why = engine.can_practice(player, ptype, intensity)
        except Exception:
            can, why = True, ""
        if not can:
            return False, why or "He can't practice right now."
        try:
            session = engine.execute_practice(
                player, ptype, intensity, duration, team=team)
        except Exception as e:
            return False, f"Session failed: {e}"
        if not session:
            return False, "Session failed."
        self._stamp_practice(player)
        return True, (f"Session complete: +{session.skill_gain:.2f} skill, "
                      f"+{session.fatigue_cost}% fatigue.")

    def _mp_release_player(self, params, team, manager):
        """Release a player whose deal has expired. A player under
        contract cannot simply be released at zero cost (lane C S1:
        release a $10M star, re-sign at the minimum, no dead cap) --
        that route is waivers or the June buyout window, exactly as
        in single-player, which has no free-release surface."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        try:
            _yrs = int(getattr(getattr(player, "contract", None),
                               "years_remaining", 0) or 0)
        except Exception:
            _yrs = 0
        if _yrs >= 1:
            return False, (f"{player.full_name} is under contract for "
                           f"{_yrs} more year(s) -- he can't be released "
                           f"for free. Use waivers, a trade, or the "
                           f"June 15-30 buyout window.")
        team.remove_player(player)
        try:
            fa_pool = self.free_agents
            if fa_pool is None:
                fa_pool = []
            if player not in fa_pool:
                fa_pool.append(player)
        except Exception:
            _log.debug("suppressed in _mp_release_player", exc_info=True)
        try:
            self.add_news(f"{player.full_name} released by {team.team_name}.")
        except Exception:
            _log.debug("suppressed in _mp_release_player", exc_info=True)
        return True, f"Released {player.full_name}."

    def _mp_injured_reserve(self, params, team, manager):
        """Put a player on IR or LTIR, or bring him back (``move``)."""
        import ir_system as irs
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        act = {"IR": irs.place_on_ir, "LTIR": irs.place_on_ltir,
               "activate": irs.activate_player}.get(params.get("move"))
        if act is None:
            return False, "That isn't an injured reserve move."
        ok, reason = act(team, player, self.current_date)
        return ok, reason or (f"{player.full_name} activated."
                              if act is irs.activate_player else
                              f"{player.full_name} placed on "
                              f"{params['move']}.")

    def _mp_return_to_junior(self, params, team, manager):
        """Return a prospect to his junior club: mirrors the single-player
        'Return to Junior' (RosterView AHL tab -> move_player ahl->prospects).

        Same gate as single-player: only SIGNED junior-aged (under-20)
        CHL prospects qualify. An ex-college player can never go back
        once he's signed an NHL deal; anyone else stays with the pro
        club. The client's word is never trusted -- eligibility is
        computed host-side.
        """
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        if getattr(player, "contract", None) is None:
            return False, (f"{player.full_name} isn't signed -- only "
                            f"signed prospects can be returned to junior.")
        try:
            import game_classes as _gc_jr
            _track = _gc_jr.junior_track_of(player)
            _jage = int(getattr(player, "age", 20) or 20)
        except Exception:
            return False, "Couldn't verify his junior eligibility."
        if not (_track == "CHL" and _jage < 20):
            if _track == "NCAA":
                _why = (f"{player.full_name} signed an NHL contract -- "
                        f"that ended his NCAA eligibility. He can only "
                        f"play in the NHL or AHL now, never back in "
                        f"college.")
            else:
                _why = (f"Only junior-aged (under-20) CHL prospects can be "
                        f"returned to junior. {player.full_name} stays "
                        f"with the pro club.")
            return False, _why
        for _attr in ("roster", "ahl_roster"):
            try:
                _lst = getattr(team, _attr, None) or []
                if player in _lst:
                    _lst.remove(player)
            except Exception:
                _log.debug("suppressed in _mp_return_to_junior", exc_info=True)
        try:
            _pros = getattr(team, "prospects", None)
            if _pros is None:
                _pros = []
                try:
                    team.prospects = _pros
                except Exception:
                    _log.debug("suppressed in _mp_return_to_junior", exc_info=True)
            if player not in _pros:
                _pros.append(player)
        except Exception:
            _log.debug("suppressed in _mp_return_to_junior", exc_info=True)
        try:
            player.playing_where = _gc_jr.junior_assignment_label(player)
        except Exception:
            _log.debug("suppressed in _mp_return_to_junior", exc_info=True)
        try:
            self.add_news(f"{player.full_name} was returned to junior "
                          f"({player.playing_where}) by {team.team_name}.")
        except Exception:
            _log.debug("suppressed in _mp_return_to_junior", exc_info=True)
        return True, f"{player.full_name} returned to junior."

    def _mp_send_to_minors(self, params, team, manager):
        """Waive-and-assign: mirrors WaiversView.place_on_waivers().

        An NMC blocks the move without the player's consent -- the host
        asks the player itself (will_waive_ntc, context="waivers"), exactly
        like single-player. The client's word is never trusted.
        """
        # Waiver window, same as single-player (transaction_windows.py).
        try:
            import transaction_windows as _tw
            _ok, _why = _tw.check_window(
                "waiver_place", getattr(self, "current_date", None))
            if not _ok:
                return False, _why
        except Exception:
            _log.debug("suppressed in _mp_send_to_minors", exc_info=True)
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        if player not in (getattr(team, "roster", None) or []):
            return False, "Only NHL-roster players go through waivers."
        try:
            import trade_engine as te
            kind, _detail = te.clause_of(player) or (None, "")
        except Exception:
            kind = None
        if kind == "NMC":
            return self._mp_begin_consent_flow(team, player, manager)
        return self._mp_demote_player(team, player)

    def _mp_set_captaincy(self, params, team, manager):
        """Set the club's captain + alternates on canonical state.

        Same 1C+2A rule the SP pickers enforce: two alternates from the
        NHL roster, no goalie letters, no double letters. A deposition
        context (established captain losing the C) runs the shared
        captaincy_change judgment consequences on the host, exactly as
        the SP manual tool does locally -- the conversation happened on
        the client, the fallout lands here.
        """
        alt_ids = params.get("alt_ids") or []
        if not isinstance(alt_ids, list):
            return False, "Malformed alternates."
        alts = [self._mp_team_player(team, pid) for pid in alt_ids]
        if len(alts) != 2 or any(a is None for a in alts):
            return False, "Pick exactly two alternates from your club."
        cap = self._mp_team_player(team, params.get("captain_id", "") or "")
        picked = ([cap] if cap is not None else []) + alts
        if len({str(getattr(pl, "id", "")) for pl in picked}) != len(picked):
            return False, "One player, one letter."
        for pl in picked:
            if self._mp_is_goalie(pl):
                return False, (f"{pl.full_name} is a goalie -- goalies "
                                "can't wear a letter (NHL Rule 6.1).")
            if pl not in (getattr(team, "roster", None) or []):
                return False, (f"{pl.full_name} isn't on the NHL roster.")
        dep = params.get("deposition") or {}
        # The host derives the deposition from canonical letters: a
        # client that simply omits "deposition" (or claims a graceful
        # tier) must not dodge the fallout or the letter-change
        # cooldown. Only "talked" is taken from the payload: whether
        # they spoke to him first is theirs to say.
        import captaincy_change as _cc
        old_c, _old_alts = _cc.current_letters(team)
        if cap is None and old_c is None:
            return False, "Choose a captain (C)."
        try:
            _started_fn = getattr(self, "_captaincy_season_started", None)
            report = _cc.apply_letter_change(
                team, cap, alts,
                today=getattr(self, "current_date", None),
                league=getattr(self, "league", None),
                season_started=bool(_started_fn(team))
                if callable(_started_fn) else False,
                talked=bool(dep.get("talked", False))
                if isinstance(dep, dict) else False)
        except ValueError as e:
            # Cooldown: letters untouched (apply_letter_change checks
            # before it writes).
            return False, str(e)
        except Exception as e:
            return False, f"Couldn't write the letters: {e}"
        for line in (report.get("news") or []):
            try:
                self.add_news(line)
            except Exception:
                _log.debug("suppressed in _mp_set_captaincy", exc_info=True)
        try:
            team._captaincy_auto_assigned = False
        except Exception:
            _log.debug("suppressed in _mp_set_captaincy", exc_info=True)
        if cap is None:
            return True, "Captaincy change applied."
        try:
            self.add_news(
                f"{team.team_name} named {cap.full_name} captain "
                f"({alts[0].full_name}, {alts[1].full_name} alternates).")
        except Exception:
            _log.debug("suppressed in _mp_set_captaincy", exc_info=True)
        return True, f"{cap.full_name} named captain."

    def _mp_set_lines(self, params, team, manager):
        """Apply a client's lineup to the canonical team.lineup.

        The client sends player IDs in the editor's nested shape; the host
        resolves them against the canonical roster (ownership validated),
        rejects dupes and non-goalies in net, then stores + flattens exactly
        like the SP editor (flatten_lineup). The next STATE_SYNC carries it
        to everyone and the sim dresses it via resolve_game_lineup.
        """
        lines = params.get("lines")
        if not isinstance(lines, dict):
            return False, "Missing lines payload."
        try:
            from quick_sim import flatten_lineup
        except Exception:
            return False, "Lineup machinery unavailable."
        nested = {}
        seen = set()
        bad = []

        def _resolve(pid):
            """Only a healthy player on the NHL roster dresses. The
            lookup also finds AHL players and prospects, and the sim
            dresses a stored lineup as it is."""
            if pid in (None, "", "None"):
                return None
            p = self._mp_team_player(team, pid)
            if p is None:
                return None
            if not any(q is p for q in (getattr(team, "roster", None) or [])):
                bad.append(f"{p.full_name} isn't on your NHL roster")
                return None
            if (bool(getattr(p, "is_injured", False))
                    or str(getattr(p, "ir_status", "None") or "None")
                    in ("IR", "LTIR")):
                bad.append(f"{p.full_name} is injured")
                return None
            return p
        # Forwards: 4 x 3 — skaters only.
        fw = lines.get("Forwards") or []
        out_fw = []
        for li in range(4):
            line = fw[li] if li < len(fw) else []
            out_line = []
            for si in range(3):
                pid = line[si] if si < len(line) else None
                p = _resolve(pid)
                if p is None:
                    out_line.append(None)
                    continue
                if self._mp_is_goalie(p):
                    return False, (f"{p.full_name} is a goalie -- "
                                   "skaters only on forward lines.")
                key = str(getattr(p, "id", ""))
                if key in seen:
                    return False, (f"{p.full_name} is dressed twice -- "
                                   "each player skates one slot.")
                seen.add(key)
                out_line.append(p)
            out_fw.append(out_line)
        nested["Forwards"] = out_fw
        # Defense: 3 x 2 — skaters only.
        df = lines.get("Defense") or []
        out_df = []
        for li in range(3):
            pair = df[li] if li < len(df) else []
            out_pair = []
            for si in range(2):
                pid = pair[si] if si < len(pair) else None
                p = _resolve(pid)
                if p is None:
                    out_pair.append(None)
                    continue
                if self._mp_is_goalie(p):
                    return False, (f"{p.full_name} is a goalie -- "
                                   "skaters only on defense pairs.")
                key = str(getattr(p, "id", ""))
                if key in seen:
                    return False, (f"{p.full_name} is dressed twice -- "
                                   "each player skates one slot.")
                seen.add(key)
                out_pair.append(p)
            out_df.append(out_pair)
        nested["Defense"] = out_df
        # Goalies: 2 — goalies only.
        gl = lines.get("Goalies") or []
        out_gl = []
        for si in range(2):
            pid = gl[si] if si < len(gl) else None
            p = _resolve(pid)
            if p is None:
                out_gl.append(None)
                continue
            if not self._mp_is_goalie(p):
                return False, (f"{p.full_name} isn't a goalie.")
            key = str(getattr(p, "id", ""))
            if key in seen:
                return False, (f"{p.full_name} is dressed twice.")
            seen.add(key)
            out_gl.append(p)
        nested["Goalies"] = out_gl
        # Special teams ride along when supplied (same keys as the editor).
        # Note: special-teamers are the same skaters dressed at even
        # strength, so duplicate detection restarts here -- it only guards
        # against one player holding two jobs on the SAME unit.
        for key in ("PP1", "PP2", "PK1", "PK2"):
            units = lines.get(key)
            if not isinstance(units, dict):
                continue
            seen_st = set()
            out_units = {}
            for ukey, plist in units.items():
                resolved = []
                for pid in plist or []:
                    p = _resolve(pid)
                    if p is None:
                        continue
                    pkey = str(getattr(p, "id", ""))
                    if pkey in seen_st:
                        return False, (f"{p.full_name} has two jobs on "
                                       f"{key} -- one player, one role.")
                    seen_st.add(pkey)
                    resolved.append(p)
                out_units[ukey] = resolved
            nested[key] = out_units
        if bad:
            return False, "Lines not saved: " + "; ".join(bad[:3]) + "."
        team.lineup = flatten_lineup(nested)
        return True, "Lines saved."

    def _mp_set_practice(self, params, team, manager):
        """Set training programs: writes the same game_manager.
        training_programs entries the practice window creates."""
        try:
            FOCUS_TO_PRACTICE_TYPE = importlib.import_module("enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE
            INTENSITY_LABEL_TO_ENUM = importlib.import_module("enhanced_practice_system").INTENSITY_LABEL_TO_ENUM
            from datetime import date as _date
        except Exception:
            return False, "Practice system isn't available."
        focus = str(params.get("focus", "") or "").strip()
        intensity = str(params.get("intensity", "") or "").strip()
        if focus not in FOCUS_TO_PRACTICE_TYPE:
            return False, (
                f"Unknown focus '{focus}'. "
                f"Valid: {', '.join(sorted(FOCUS_TO_PRACTICE_TYPE))}.")
        if intensity not in INTENSITY_LABEL_TO_ENUM:
            return False, (
                f"Unknown intensity '{intensity}'. "
                f"Valid: {', '.join(sorted(INTENSITY_LABEL_TO_ENUM))}.")
        gm = getattr(self, "game_manager", None)
        if gm is None:
            return False, "No game manager."
        if not hasattr(gm, "training_programs") or \
                gm.training_programs is None:
            gm.training_programs = {}
        game_today = getattr(self, "current_date", None) or _date.today()
        ids = params.get("player_ids") or []
        if ids:
            players = [self._mp_team_player(team, pid) for pid in ids]
            players = [p for p in players if p is not None]
            if not players:
                return False, "No matching players on your club."
        else:
            players = list(getattr(team, "roster", []) or [])
        # SP parity: the Development Center stamps int keys
        # (gm.training_programs[player.id]) and runs a first session
        # immediately through the practice engine. String keys would
        # never match the int-keyed lookup in _process_training_programs.
        PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
        FOCUS_TO_PRACTICE_TYPE = importlib.import_module("enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE
        INTENSITY_LABEL_TO_ENUM = importlib.import_module("enhanced_practice_system").INTENSITY_LABEL_TO_ENUM
        _engine = PracticeEngine()
        _ptype = FOCUS_TO_PRACTICE_TYPE.get(focus)
        _intensity = INTENSITY_LABEL_TO_ENUM.get(intensity)
        _applied, _skipped = [], []
        for pl in players:
            _gate_ok, _gate_why = self._practice_gate(pl)
            if not _gate_ok:
                _skipped.append(getattr(pl, "full_name", "?"))
                continue
            try:
                _can, _why = _engine.can_practice(pl, _ptype, _intensity)
            except Exception:
                _can, _why = True, ""
            if not _can:
                _skipped.append(getattr(pl, "full_name", "?"))
                continue
            try:
                gm.training_programs[getattr(pl, "id", "")] = {
                    "focus": focus, "intensity": intensity,
                    "assigned": game_today,
                    "team": getattr(team, "team_name", ""),
                    "player_name": getattr(pl, "full_name", ""),
                }
                # First session runs now, exactly like the SP assignment.
                _engine.execute_practice(pl, _ptype, _intensity, 60, 12,
                                         team=team)
                self._stamp_practice(pl)
                _applied.append(pl)
            except Exception:
                _skipped.append(getattr(pl, "full_name", "?"))
        if not _applied:
            return False, ("Nobody could train right now"
                           + (f": {', '.join(_skipped[:3])}"
                              if _skipped else "."))
        _msg = (f"Practice set: {focus} / {intensity} "
                f"for {len(_applied)} players.")
        if _skipped:
            _msg += f" ({len(_skipped)} skipped -- too fatigued.)"
        return True, _msg

    def _mp_set_tactics(self, params, team, manager):
        """Apply a client's tactics to the canonical team tactics state.

        The whiteboard edits the seven zone modules (team.tactics dict);
        line_matchups ride along. Every value is validated against the
        tactics catalogs -- unknown modules/keys are rejected, never
        defaulted. The next STATE_SYNC carries it to the sim.
        """
        tactics = params.get("tactics")
        if not isinstance(tactics, dict):
            return False, "Missing tactics payload."
        try:
            import tactics as tx
        except Exception:
            return False, "Tactics machinery unavailable."
        changed = []
        modules = tactics.get("modules")
        if isinstance(modules, dict):
            if not isinstance(getattr(team, "tactics", None), dict):
                team.tactics = {}
            for mod, key in modules.items():
                mod = str(mod)
                catalog = tx.CATALOGS.get(mod)
                if catalog is None:
                    return False, f"Unknown tactics module: {mod!r}."
                key = str(key)
                if key not in catalog:
                    return False, f"Invalid {mod} system: {key!r}."
                if team.tactics.get(mod) != key:
                    # SP parity: install through the shared helper so the
                    # room's learning-curve familiarity hit applies exactly
                    # as it does on the single-player whiteboard (it also
                    # busts the tactics cache).
                    if tx.set_team_system(team, mod, key):
                        changed.append(mod)
                    else:
                        return False, f"Couldn't install {mod} system."
        if "line_matchups" in tactics:
            lm = tactics["line_matchups"]
            if not isinstance(lm, dict):
                return False, "Invalid line_matchups."
            cur = getattr(team, "line_matchups",
                          {"F": [None] * 4, "D": [None] * 3})
            if not isinstance(cur, dict):
                cur = {"F": [None] * 4, "D": [None] * 3}
            for side, want in (("F", 4), ("D", 3)):
                vals = lm.get(side)
                if vals is None:
                    continue
                if not isinstance(vals, list) or len(vals) != want:
                    return False, f"Invalid line_matchups[{side}]."
                clean = []
                for v in vals:
                    if v is None:
                        clean.append(None)
                        continue
                    try:
                        iv = int(v)
                    except (TypeError, ValueError):
                        return False, f"Invalid matchup value: {v!r}."
                    if not 1 <= iv <= 4:
                        return False, f"Invalid matchup value: {v!r}."
                    clean.append(iv)
                cur[side] = clean
            team.line_matchups = cur
            changed.append("line_matchups")
        if not changed:
            return False, "Nothing to change."
        return True, "Tactics saved."

    def _mp_start_practice_plan(self, params, team, manager):
        """Start a multi-day practice plan: mirrors the practice view's
        schedule_practice call against the canonical state."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        try:
            PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
            PracticeIntensity = importlib.import_module("enhanced_practice_system").PracticeIntensity
            ptype = PracticeType(params.get("practice_type", ""))
            intensity = PracticeIntensity(params.get("intensity", ""))
            total = int(params.get("total_sessions", 0))
            per_week = params.get("per_week")
            per_week = int(per_week) if per_week not in (None, "") else None
        except (ValueError, TypeError):
            return False, "Invalid practice plan parameters."
        if total <= 0:
            return False, "Practice plan needs at least one session."
        try:
            engine = getattr(self, "practice_engine", None)
            if engine is None:
                # Fall back to a fresh engine (takes no constructor args;
                # histories are module-level shared state).
                PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
                engine = PracticeEngine()
            result = engine.schedule_practice(player, ptype, intensity, total,
                                              per_week=per_week)
        except Exception as e:
            return False, f"Practice scheduling failed: {e}"
        if getattr(result, "success", False):
            return True, f"Practice plan started for {player.full_name}."
        return False, getattr(result, "message", "Schedule failed.")
