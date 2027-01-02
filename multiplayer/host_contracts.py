# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host side of multiplayer. Signings, extensions, offer sheets, arbitration and qualifying offers.

A mixin of game_manager_mp.MultiplayerMixin: self is the GameManager.
"""
import logging

_log = logging.getLogger("puck_dynasty.mp")


class ContractHandlers:
    def _mp_arbitration_walkaway(self, params, team, manager):
        """Walk away from an arbitration award (48h) or accept it.

        One-shot, claim-before-effect (SP parity): the canonical
        message in the acting club's inbox is the authorization and
        names the player/award -- params player_id is never trusted,
        so a replayed accept-then-walk flip, a duplicate copy, or a
        forged message_id (which used to zero any player's salary on
        "accept") spends and mutates nothing."""
        import rfa_system as _rfa
        walk_away = bool(params.get("walk_away", False))
        msg = self._mp_find_inbox_msg(team, params.get("message_id", ""))
        if msg is None \
                or getattr(msg, "action_type", None) \
                != "arbitration_walkaway" \
                or getattr(msg, "action_done", False):
            return False, "That arbitration decision was already made."
        data = getattr(msg, "action_data", None) or {}
        if not isinstance(data, dict):
            data = {}
        person = self._mp_team_player(team, data.get("player_id"))
        if person is None:
            return False, "That player isn't on your club."
        try:
            aav = int(data.get("award_aav", 0) or 0)
            term = int(data.get("term_years", 1) or 1)
        except (TypeError, ValueError):
            return False, "That arbitration award is malformed."
        if not walk_away and aav <= 0:
            return False, "That arbitration award is malformed."
        # Claim before any effect (persisted guard state first,
        # duplicate copies retired with it).
        if self._mp_claim_inbox_single(
                team, params.get("message_id", ""),
                "arbitration_walkaway") is None:
            return False, "That arbitration decision was already made."
        if not walk_away:
            # Accept: sign at the awarded terms (mirrors the SP path,
            # which mutates the acting club's player, not user_team's).
            c = getattr(person, "contract", None)
            if c is not None:
                c.salary = aav
                c.years_remaining = term
        with self._mp_acting_as(team):
            try:
                res = _rfa.apply_walk_away(
                    self, self.league, team,
                    getattr(person, "id", None), walk_away)
            except Exception as e:
                return False, f"Arbitration decision failed: {e}"
        return (True, "Walked away from the award." if walk_away else
                "Award accepted.") if (res or {}).get("ok") else \
            (False, str((res or {}).get("reason", "decision failed")))

    def _mp_extend_contract(self, params, team, manager):
        """Extend / renegotiate a roster player's deal, clauses included."""
        player = self._mp_team_player(team, params.get("player_id", ""))
        if player is None:
            return False, "That player isn't on your club."
        try:
            salary = int(params.get("salary", 0))
            years = int(params.get("years", 0))
        except (TypeError, ValueError):
            return False, "Invalid contract terms."
        contract = getattr(player, "contract", None)
        if contract is None:
            return False, "That player has no contract to extend."
        # Extensions are a final-year privilege, same as single-player:
        # no mid-deal renegotiations.
        try:
            _yrs_left = int(getattr(contract, "years_remaining", 1) or 1)
        except Exception:
            _yrs_left = 1
        if _yrs_left > 1:
            return False, (f"{player.full_name} has {_yrs_left} years left -- "
                           f"extensions are for the final year of a deal.")
        # Shared gates: league minimum, 20%-of-cap max, 8-year max for
        # extensions, live-cap budget for the raise.
        ok, err = self._validate_contract_terms(player, salary, years,
                                                extension=True, team=team)
        if not ok:
            return False, err
        try:
            from salary_cap_system import player_aav as _paav_ex
            old_salary = int(_paav_ex(player) or 0)
        except Exception:
            old_salary = int(getattr(contract, "salary", 0) or 0)
        # A pending extension's raise lands next season, not against
        # today's cap room (SP validate skips the budget check too);
        # only an immediate (expired-deal) extension must fit now.
        if _yrs_left <= 0 and salary - old_salary > self._mp_cap_room(team):
            return False, "Not enough cap space for that raise."
        kind = str(params.get("clause", "none") or "none").lower()
        if kind not in ("none", "ntc", "nmc", "mntc"):
            return False, f"Unknown clause: {params.get('clause')}"
        # One pending extension at a time (SP parity).
        try:
            from salary_cap_system import has_pending_extension as _hpe
            if _hpe(player):
                return False, (f"{player.full_name} already has a signed "
                               f"extension starting when his current "
                               f"deal expires.")
        except Exception:
            _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        # Clause eligibility is checked WITHOUT mutating: a rejected
        # offer must leave the current deal (clause included) intact.
        if kind != "none":
            try:
                import trade_engine as _te_el
                if not _te_el.clause_eligible(player):
                    return False, (f"{player.full_name} isn't eligible "
                                   f"for that clause.")
            except Exception:
                _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        # The player decides, same as single-player: negotiate_contract
        # against the effective offer (salary + clause value). No
        # league-minimum extensions of stars (lane C S1).
        try:
            import trade_engine as _te_ex
            _demand_ex = _te_ex.clause_demand_score(
                player, team, getattr(self, "league", None))
            _clause_val_ex = _te_ex.clause_annual_value(player, kind) \
                if _demand_ex > 0.25 else 0
        except Exception:
            _clause_val_ex = 0
        import extension_talks
        _today = getattr(self, "current_date", None)
        _why = extension_talks.refusal(player, _today)
        if _why:
            return False, _why
        try:
            accepted = extension_talks.decide(
                player, salary + _clause_val_ex, years, _today)
        except Exception:
            accepted = False
        if not accepted:
            return False, (f"{player.full_name} rejected that extension "
                           f"offer.")
        # Pending extension (SP parity): the new deal starts at
        # expiry; this season's cap hit stands. An already-expired
        # deal takes the terms immediately.
        try:
            from salary_cap_system import apply_extension_terms as _aet
            _mode = _aet(contract, salary, years)
        except Exception:
            return False, "Extension couldn't be filed -- try again."
        if _mode == "immediate":
            contract.signing_bonus = 0  # no stale bonus rides along
            try:
                import trade_engine as _te_clr2
                _te_clr2.clear_retention_state(player)
            except Exception:
                _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        # Clause for the new deal: clear, then re-stamp (eligibility
        # already verified above).
        try:
            contract.no_trade_clause = False
            contract.no_movement_clause = False
            contract.modified_ntc_teams = 0
            contract.ntc_waiver_for = ""
        except Exception:
            _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        if kind != "none":
            try:
                import trade_engine as te
                list_size = 10
                try:
                    list_size = int(params.get("clause_teams", 10) or 10)
                except (TypeError, ValueError):
                    _log.debug("suppressed in _mp_extend_contract", exc_info=True)
                te.apply_clause_to_contract(
                    contract, kind, list_size=list_size, player=player)
            except Exception:
                _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        try:
            self.add_news(
                f"{player.full_name} extended by {team.team_name}: "
                f"{years} years at ${salary:,}/year"
                + (f" ({kind.upper()})" if kind != "none" else "")
                + (" (starts when his current deal expires)."
                   if _mode == "pending" else "."))
        except Exception:
            _log.debug("suppressed in _mp_extend_contract", exc_info=True)
        return True, (f"Extended {player.full_name} "
                      f"({years}y, ${salary:,}/yr"
                      f"{', ' + kind.upper() if kind != 'none' else ''}"
                      f"{', pending' if _mode == 'pending' else ''}).")

    def _mp_find_free_agent(self, player_id):
        pid = str(player_id or "")
        try:
            for p in self.free_agents or []:
                if str(getattr(p, "id", "")) == pid:
                    return p
        except Exception:
            _log.debug("suppressed in _mp_find_free_agent", exc_info=True)
        return None

    def _mp_offer_sheet(self, params, team, manager):
        """Present an offer sheet to an RFA: mirrors the offer-sheet UI's
        _present_offer_sheet flow against the canonical state. The host
        runs window/compensation/cap/willingness/match checks and executes
        the same rfa_system helpers single-player uses."""
        try:
            import rfa_system as _rfa
        except Exception:
            return False, "Offer sheets aren't available."
        # Find the RFA player: search all teams' RFAs for the ID.
        _pid = str(params.get("player_id", ""))
        player, original_team = None, None
        try:
            for _t in getattr(getattr(self, "league", None), "teams", []) or []:
                for _p in getattr(_t, "roster", []) or []:
                    if str(getattr(_p, "id", "")) == _pid:
                        # Real RFA test (expired deal, not UFA-eligible).
                        # The old contract.restricted flag does not exist
                        # on Contract, so this handler was dead.
                        if _rfa.is_rfa(_p):
                            player, original_team = _p, _t
                            break
                if player is not None:
                    break
        except Exception:
            _log.debug("suppressed in _mp_offer_sheet", exc_info=True)
        if player is None:
            return False, "That player isn't an RFA."
        if original_team is team:
            return False, "You can't offer-sheet your own player."
        if getattr(player, "offer_sheet_pending", False):
            return False, (f"{player.full_name} already has an offer sheet "
                           f"waiting on {original_team.team_name}.")
        try:
            aav = int(params.get("aav", 0))
            years = int(params.get("years", 0))
        except (TypeError, ValueError):
            return False, "Invalid offer sheet terms."
        if aav <= 0 or years <= 0:
            return False, "Offer sheet needs a positive AAV and term."
        # Same term rulebook as every signing (league min, 20%-of-cap
        # max, max term) -- no 50-year sheets.
        _ok_terms, _err_terms = self._validate_contract_terms(
            player, aav, years, extension=False, team=team)
        if not _ok_terms:
            return False, _err_terms
        league = getattr(self, "league", None)
        # 1. Window.
        try:
            import transaction_windows as _tw
            _ok, _why = _tw.check_window(
                "offer_sheet", getattr(self, "current_date", None))
            if not _ok:
                return False, _why
        except Exception:
            _log.debug("suppressed in _mp_offer_sheet", exc_info=True)
        # 2. Compensation + own picks (same fallback the engine uses:
        # walk forward through the club's own upcoming picks).
        label, picks = _rfa.offer_sheet_compensation(
            aav, _rfa._cap_of(getattr(self, "league", None)), years=years)
        try:
            _yr = int(getattr(league, "season_year", 2026) or 2026) + 1
            _missing = []
            _used = set()
            for _rnd in picks or []:
                _found = None
                for _yy in range(_yr, _yr + 7):
                    _cand = _rfa.own_pick_available(team, _yy, _rnd)
                    if _cand is not None and id(_cand) not in _used:
                        _found = _cand
                        _used.add(id(_cand))
                        break
                if _found is None:
                    _missing.append(_rnd)
            if _missing:
                return False, (
                    f"You don't hold your own picks for the required "
                    f"compensation ({label}).")
        except Exception:
            _log.debug("suppressed in _mp_offer_sheet", exc_info=True)
        # 3. Cap + roster room.
        try:
            from salary_cap_system import cap_breakdown as _cb
            _space = int(_cb(team).get("space", 0) or 0)
        except Exception:
            _space = 0
        if _space < aav:
            return False, f"Not enough cap space: ${_space:,} vs ${aav:,}/yr."
        if len(getattr(team, "roster", []) or []) >= 23:
            return False, "Your NHL roster is full (23/23)."
        # 4. Player willingness. His agent hears three, as in single player.
        import extension_talks
        _today = getattr(self, "current_date", None)
        _closed = extension_talks.agent_closed(player, _today, team.team_name)
        if _closed:
            return False, _closed
        try:
            import player_decision as _pd
            willing, _appeal, reasons = _pd.player_accepts_offer_sheet(
                player, team, aav, years, original_team,
                league=league, app=self, rng=getattr(self, "_rng", None))
        except Exception:
            _log.warning("offer-sheet decision failed", exc_info=True)
            return False, "His camp couldn't be reached -- try again."
        if not willing:
            extension_talks.note_refusal(player, _today,
                                         team.team_name)
            _why_txt = f" {reasons[0]}" if reasons else ""
            return False, f"{player.full_name} won't sign.{_why_txt}"
        # 5. Match or decline. A human original club (the host's or
        # another client's) decides for itself: the same 7-day match
        # message July sends, in that club's inbox. Only an AI club
        # uses ai_match_decision.
        try:
            from game_classes import is_human_managed as _human
            _orig_human = bool(_human(original_team))
        except Exception:
            _orig_human = False
        if _orig_human:
            try:
                _rfa._queue_offer_sheet_match(
                    self, league, team, original_team, player, aav, years,
                    label, player_reasons=reasons)
            except Exception as e:
                return False, f"Offer sheet failed: {e}"
            return True, (f"Offer sheet sent. {original_team.team_name} "
                          f"have 7 days to match or take {label}.")
        try:
            if _rfa.ai_match_decision(original_team, player, aav, label):
                mres = _rfa.apply_offer_sheet_matched(
                    league, team, original_team, player, aav, years, app=self)
                return True, (f"{original_team.team_name} matched. "
                              f"He stays.")
            res = _rfa.execute_offer_sheet(
                league, team, original_team, player, aav, years,
                app=self, rng=getattr(self, "_rng", None))
        except Exception as e:
            return False, f"Offer sheet failed: {e}"
        if not res.get("ok"):
            return False, f"The sheet failed: {res.get('reason', 'unknown')}."
        try:
            self.add_news(res.get("story", ""))
        except Exception:
            _log.debug("suppressed in _mp_offer_sheet", exc_info=True)
        return True, f"He's yours! {label} goes to {original_team.team_name}."

    def _mp_offer_sheet_match(self, params, team, manager):
        """Match an offer sheet or take the pick compensation.

        Not claimed before the effect (a cap-refused match leaves the
        choice open, SP parity); the primitive's pending-message
        search + copy retirement is the one-shot. A spent named copy
        is still refused up front so it cannot reach a duplicate a
        sync divergence left pending, and the player id comes from
        the canonical message, not params."""
        import rfa_system as _rfa
        match = bool(params.get("match", False))
        if self._mp_inbox_decision_spent(
                team, params.get("message_id", ""), "offer_sheet_match"):
            return False, "That offer-sheet decision was already made."
        with self._mp_acting_as(team):
            try:
                res = _rfa.apply_offer_sheet_match(
                    self, self.league,
                    ((getattr(self._mp_find_inbox_msg(
                        team, params.get("message_id", "")), "action_data",
                        None) or {}).get("player_id")
                     or params.get("player_id")),
                    match)
            except Exception as e:
                return False, f"Offer-sheet decision failed: {e}"
        if (res or {}).get("ok"):
            self._mp_force_inbox_done(team, params.get("message_id", ""))
        return (True, "Offer sheet matched." if match else
                "Took the compensation.") if (res or {}).get("ok") else \
            (False, str((res or {}).get("reason", "decision failed")))

    def _mp_offer_sheet_trade_alt(self, params, team, manager):
        """Accept the sign-and-trade package or take the picks.

        Same one-shot shape as _mp_offer_sheet_match: primitive
        pending-message search, spent named copy refused up front,
        player id from the canonical message."""
        import rfa_system as _rfa
        accept = bool(params.get("accept", False))
        if self._mp_inbox_decision_spent(
                team, params.get("message_id", ""),
                "offer_sheet_trade_alt"):
            return False, "That trade-alternative decision was already made."
        with self._mp_acting_as(team):
            try:
                res = _rfa.apply_offer_sheet_trade_alt(
                    self, self.league,
                    ((getattr(self._mp_find_inbox_msg(
                        team, params.get("message_id", "")), "action_data",
                        None) or {}).get("player_id")
                     or params.get("player_id")),
                    accept)
            except Exception as e:
                return False, f"Trade-alternative decision failed: {e}"
        if (res or {}).get("ok"):
            self._mp_force_inbox_done(team, params.get("message_id", ""))
        return (True, "Sign-and-trade accepted." if accept else
                "Took the compensation.") if (res or {}).get("ok") else \
            (False, str((res or {}).get("reason", "decision failed")))

    def _mp_rfa_qualify(self, params, team, manager):
        """Extend or decline a qualifying offer for one RFA.

        One-shot per card, claim-before-effect (SP parity): the
        canonical message is the authorization, so qualify/non-tender
        flips, repeat July-mechanics rolls through a duplicate copy,
        unnamed players and forged message_ids spend/mutate nothing.
        The player is resolved on the acting club first and his
        canonical id passed on -- the wire carries player_id as a
        string while Player.id is an int and the primitive compares
        with ==, so the old handler always failed player_not_found
        yet still recorded decided/action_done, silently bricking
        the decision (buttons retired, QO never extended)."""
        import rfa_system as _rfa
        qualify = bool(params.get("qualify", False))
        person = self._mp_team_player(team, params.get("player_id", ""))
        if person is None:
            return False, "That player isn't on your club."
        if self._mp_claim_inbox_card(
                team, params.get("message_id", ""), "rfa_qualifying",
                getattr(person, "id", None), qualify) is None:
            return False, "That qualifying decision was already made."
        with self._mp_acting_as(team):
            try:
                res = _rfa.apply_qualifying_decision(
                    self, self.league, team,
                    getattr(person, "id", None), qualify)
            except Exception as e:
                return False, f"Qualifying decision failed: {e}"
        ok = bool((res or {}).get("ok", True))
        return (True, "Qualifying offer extended." if qualify else
                "Player non-tendered.") if ok else \
            (False, str((res or {}).get("reason", "decision failed")))

    def _mp_sign_free_agent(self, params, team, manager):
        """Offer a free agent a contract: same agent-ask acceptance
        and consideration period single-player faces -- a qualifying
        offer is a bid, never an instant signing."""
        # ELC branch: the client is signing an unsigned rights-held prospect.
        # Route through the same negotiated ELC path as single-player, with
        # the acting manager's team (not the host's user_team).
        if params.get("elc"):
            _pid = str(params.get("player_id", ""))
            _prospect = None
            try:
                for _p in getattr(team, "prospects", []) or []:
                    if str(getattr(_p, "id", "")) == _pid:
                        _prospect = _p
                        break
            except Exception:
                _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
            if _prospect is None:
                return False, "That prospect isn't in your system."
            try:
                _res = self.handle_elc_offer(
                    _prospect, params.get("salary", 0),
                    params.get("signing_bonus", 0),
                    params.get("performance_bonus", 0), team=team)
            except Exception as e:
                return False, f"ELC signing failed: {e}"
            _v = (_res or {}).get("verdict")
            if _v == "accepted":
                return True, f"Signed {_prospect.full_name} to an ELC."
            return False, (_res or {}).get("note") or f"ELC offer {_v}."
        player = self._mp_find_free_agent(params.get("player_id", ""))
        if player is None:
            return False, "That player is no longer a free agent."
        # CBA buyout re-signing ban (same gate as single-player): a
        # club cannot re-sign a player it bought out for one year.
        try:
            from buyout_window import buyout_re_sign_banned as _banned_mp
            if _banned_mp(player, getattr(team, "team_name", ""),
                          getattr(self, "current_date", None)):
                return False, (f"{player.full_name} was bought out by "
                               f"your club -- the CBA bars re-signing "
                               f"him for one year.")
        except Exception:
            return False, "Could not verify signing eligibility."
        # Dec-1 ineligible RFAs can't sign anywhere (SP parity).
        try:
            import roster_limits as _rl_mp
            _ok_sign, _why_sign = _rl_mp.can_sign_player(player)
            if not _ok_sign:
                return False, _why_sign
        except Exception:
            _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
        # Draft lock: draft-eligible players can't be signed as free agents
        # (shared rule with single-player -- no sidestepping the draft).
        try:
            from draft_generator import player_locked_by_draft as _locked
            if _locked(player):
                return False, (f"{player.full_name} is draft-eligible and "
                               f"can't be signed as a free agent.")
        except Exception:
            _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
        try:
            salary = int(params.get("salary", 0))
            years = int(params.get("years", 0))
        except (TypeError, ValueError):
            return False, "Invalid contract terms."
        # Same rulebook as single-player: league minimum, 20%-of-cap max,
        # 7-year max for new deals, live-cap budget, draft lock.
        ok, err = self._validate_contract_terms(player, salary, years,
                                                extension=False, team=team)
        if not ok:
            return False, err
        if len(getattr(team, "roster", []) or []) >= 23:
            return False, "Roster is full (23)."
        bonus = 0
        try:
            bonus = max(0, int(params.get("signing_bonus", 0) or 0))
        except (TypeError, ValueError):
            _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
        if salary + bonus > self._mp_cap_room(team):
            return False, "Not enough cap space."
        ntc = bool(params.get("ntc", False))
        try:
            import trade_engine as te
            if ntc and not te.clause_eligible(player):
                return False, \
                    f"{player.full_name} isn't eligible for a no-trade clause."
        except Exception:
            _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
        contract = getattr(player, "contract", None)
        if contract is None:
            return False, "That player has no contract to sign."
        # Same market as single-player (lane C S1): the agent's ask
        # decides. >=90% of ask becomes a consideration BID (the
        # player fields competing offers for days, then signs with
        # the most appealing club); 70-90% counters; below rejects.
        # No instant league-minimum signings of stars.
        _clause_kind = "ntc" if ntc else "none"
        try:
            import trade_engine as _te_mp
            _demand_mp = _te_mp.clause_demand_score(
                player, team, getattr(self, "league", None))
            _clause_val_mp = _te_mp.clause_annual_value(
                player, _clause_kind) if _demand_mp > 0.25 else 0
        except Exception:
            _clause_val_mp = 0
        import extension_talks
        _today = getattr(self, "current_date", None)
        _closed = extension_talks.agent_closed(player, _today, team.team_name)
        if _closed:
            return False, _closed
        asking = self._fa_asking_price(player, clause_kind=_clause_kind,
                                       team=team)
        effective = salary + bonus + _clause_val_mp
        if effective < asking * 0.9:
            extension_talks.note_refusal(player, _today,
                                         team.team_name)
        if effective < asking * 0.7:
            return False, (f"{player.full_name}'s camp rejected that "
                           f"outright -- they're asking about "
                           f"${asking:,}/yr.")
        if effective < asking * 0.9:
            return False, (f"{player.full_name}'s camp countered: "
                           f"about ${asking:,}/yr gets it done.")
        try:
            import ufa_consideration as _uc_mp
            _cons = _uc_mp.submit_ufa_offer(
                self, getattr(self, "league", None), player, team,
                salary, years, is_user=False,
                clause_kind=_clause_kind, clause_size=10,
                signing_bonus=bonus)
        except Exception:
            _cons = None
        if _cons is None:
            # Fail closed: never fall back to an instant signing.
            return False, "The offer couldn't be filed -- try again."
        _days = int(_cons.get("days_left", 4) or 4)
        try:
            self.add_news(
                f"{player.full_name} is fielding offers "
                f"({team.team_name}: {years} years at ${salary:,}/year) "
                f"-- decision in about {_days} days.")
        except Exception:
            _log.debug("suppressed in _mp_sign_free_agent", exc_info=True)
        return True, (f"Offer filed for {player.full_name} "
                      f"({years}y, ${salary:,}/yr). He's considering "
                      f"offers and will decide in about {_days} days.")
