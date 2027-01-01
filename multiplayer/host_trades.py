# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host side of multiplayer. Trades between clubs, no-trade answers and the trade block.

A mixin of game_manager_mp.MultiplayerMixin: self is the GameManager.
"""
import logging

_log = logging.getLogger("puck_dynasty.mp")


class TradeHandlers:
    def _mp_propose_trade(self, params, team, manager):
        """Route a client's trade proposal: validate + resolve assets
        against canonical state, clear movement-clause waivers (the
        single-player askyesnocancel flow, over the wire), then send the
        offer to an AI club, the host's club, or another human's club."""
        import trade_engine as te
        partner = self._mp_find_team(params.get("partner_team_id", ""))
        if partner is None:
            return False, "Unknown partner team."
        if partner is team:
            return False, "You can't trade with yourself."
        # Event boundary: the trade freeze / deadline applies to MP
        # proposals exactly like the SP trade UI (te.trades_allowed).
        try:
            if not te.trades_allowed(str(getattr(self, "current_date", "")),
                                     getattr(self, "league", None)):
                return False, ("Trading is frozen right now "
                               "(trade freeze / deadline).")
        except Exception:
            _log.debug("suppressed in _mp_propose_trade", exc_info=True)
        offer = params.get("offer") or {}
        if not isinstance(offer, dict):
            return False, "Malformed offer."

        def _ids(key):
            v = offer.get(key) or []
            return [str(x) for x in v] if isinstance(v, list) else []

        out_pids, in_pids = _ids("players_out"), _ids("players_in")
        out_kids, in_kids = _ids("picks_out"), _ids("picks_in")
        # Duplicate assets were valued twice while moving once
        # (lane C S2); the same asset on both sides is impossible.
        for _lst in (out_pids, in_pids, out_kids, in_kids):
            if len(set(_lst)) != len(_lst):
                return False, "Duplicate asset in the offer."
        if (set(out_pids) & set(in_pids)) or \
                (set(out_kids) & set(in_kids)):
            return False, "The same asset can't be on both sides."
        if not out_pids and not out_kids:
            return False, "You're not offering anything."
        if not in_pids and not in_kids:
            return False, "You're not asking for anything."
        out_players = [self._mp_team_player(team, pid) for pid in out_pids]
        in_players = [self._mp_team_player(partner, pid) for pid in in_pids]
        out_picks = [self._mp_team_pick(team, kid) for kid in out_kids]
        in_picks = [self._mp_team_pick(partner, kid) for kid in in_kids]
        if any(p is None for p in out_players):
            return False, "One of your offered players isn't on your roster."
        if any(p is None for p in in_players):
            return False, \
                "One of the requested players isn't on their roster."
        if any(k is None for k in out_picks):
            return False, "One of your offered picks isn't yours."
        if any(k is None for k in in_picks):
            return False, "One of the requested picks isn't theirs."
        retention = {}
        for pid, pct in (offer.get("retention") or {}).items():
            try:
                pct = float(pct)
            except (TypeError, ValueError):
                return False, "Invalid retention term."
            if not 0 < pct <= 50:
                return False, "Retention must be 1-50%."
            if str(pid) not in out_pids:
                return False, "Retention on a player you're not moving."
            retention[str(pid)] = pct
        protection = {}
        for kid, prot in (offer.get("pick_protection") or {}).items():
            if prot not in ("", "top-3", "top-10", "lottery"):
                return False, f"Unknown pick protection: {prot}."
            if prot and str(kid) not in out_kids:
                return False, "Protection on a pick you're not moving."
            if prot:
                protection[str(kid)] = prot

        proposal = {
            "proposer_team_id": team.team_name,
            "partner_team_id": partner.team_name,
            "manager": manager,
            "players_out": out_pids,
            "players_in": in_pids,
            "picks_out": out_kids,
            "picks_in": in_kids,
            "retention": retention,
            "pick_protection": protection,
        }
        # Movement-clause preflight on the proposer's own players, exactly
        # like the trade screen's askyesnocancel: ask him / remove him /
        # cancel. Over the wire this becomes NTC_WAIVER_REQUEST prompts.
        league = getattr(self, "league", None)
        try:
            vetoes = te.trade_vetoes(team, partner, out_players, league)
        except Exception:
            vetoes = []
        if vetoes:
            return self._mp_begin_waiver_flow(proposal, team, partner,
                                              vetoes, manager)
        return self._mp_route_trade_offer(proposal)

    def _mp_after_deadline_tick(self):
            """Sync clients after an authorized deadline-clock tick.

            No date changes on a tick, so no CONTINUE_DAY -- just the fresh
            state (trades break on ticks) plus a checkpoint, on the worker
            thread like the normal end-of-day path.
            """
            try:
                host = self.mp_host
                label = f"Deadline clock {self.current_date}"
                cpm = getattr(self, 'checkpoint_manager', None)
                pre = (lambda: cpm.checkpoint(label)) \
                    if cpm is not None else None
                host.broadcast_state_async(label, pre_broadcast=pre)
            except Exception as e:
                print(f"Multiplayer tick broadcast failed (non-fatal): {e}")

    def _mp_begin_waiver_flow(self, proposal, team, partner, vetoes,
                                  manager):
            """Stash a proposal behind clause-waiver prompts; ask about the
            first veto now. Returns (True, status, no-broadcast)."""
            import uuid as _uuid
            waiver_id = _uuid.uuid4().hex[:10]
            session_id = self._mp_peer_session_for_team(team.team_name)
            if session_id is None:
                return False, "Could not reach your client."
            self._mp_pending_ntc[waiver_id] = {
                "kind": "trade",
                "proposal": proposal,
                "vetoes": [{"player_id": str(getattr(v["player"], "id", "")),
                            "player_name": getattr(v["player"], "full_name",
                                                   "player"),
                            "clause": v.get("detail") or v.get("clause", "NTC"),
                            "dest": partner.team_name}
                           for v in vetoes],
                "veto_idx": 0,
                "team_id": team.team_name,
                "partner_id": partner.team_name,
            }
            return self._mp_send_next_waiver(waiver_id, session_id)

    def _mp_route_trade_offer(self, proposal):
            """Send a waiver-cleared proposal to its destination: instant AI
            evaluation, a host popup, or a routed offer to another human.
            Returns (ok, detail, broadcast)."""
            import trade_engine as te
            team = self._mp_find_team(proposal["proposer_team_id"])
            partner = self._mp_find_team(proposal["partner_team_id"])
            if team is None or partner is None:
                return False, "A club involved is gone.", True
            # Re-resolve assets against canonical state: rosters may have
            # moved since the proposal was built (waiver prompts take time).
            out_players = [self._mp_team_player(team, pid)
                           for pid in proposal["players_out"]]
            in_players = [self._mp_team_player(partner, pid)
                          for pid in proposal["players_in"]]
            out_picks = [self._mp_team_pick(team, kid)
                         for kid in proposal["picks_out"]]
            in_picks = [self._mp_team_pick(partner, kid)
                        for kid in proposal["picks_in"]]
            if any(p is None for p in out_players + in_players) or \
                    any(k is None for k in out_picks + in_picks):
                self._mp_clear_proposal_waivers(proposal)
                return False, \
                    "An asset changed clubs while you negotiated -- re-propose.", \
                    True
            proposal["_out_players"] = out_players
            proposal["_in_players"] = in_players
            proposal["_out_picks"] = out_picks
            proposal["_in_picks"] = in_picks

            league = getattr(self, "league", None)
            partner_session = self._mp_peer_session_for_team(partner.team_name)
            is_host_team = bool(getattr(partner, "is_user_team", False))

            if partner_session is not None:
                # Human-to-human: the other manager gets the offer live.
                import uuid as _uuid
                offer_id = _uuid.uuid4().hex[:10]
                self._mp_pending_offers[offer_id] = proposal
                offer_wire = self._mp_serialize_offer(
                    proposal, out_players, in_players, out_picks, in_picks)
                try:
                    peer_name = ""
                    try:
                        peer = self.mp_host.find_peer_by_team(partner.team_name)
                        peer_name = getattr(peer, "name", "")
                    except Exception:
                        _log.debug("suppressed in _mp_route_trade_offer", exc_info=True)
                    self.mp_host.send_trade_offer(
                        partner_session, offer_id, team.team_name,
                        proposal["manager"], offer_wire)
                except Exception:
                    self._mp_pending_offers.pop(offer_id, None)
                    self._mp_clear_proposal_waivers(proposal)
                    return False, "Could not reach the other manager.", True
                return (True,
                        f"Offer sent to {peer_name or partner.team_name} -- "
                        f"awaiting their answer.",
                        False)
            if is_host_team:
                return self._mp_offer_to_host(proposal, team, partner,
                                              out_players, in_players,
                                              out_picks, in_picks)
            # A club a person runs whose GM is offline (a dropped
            # connection, or between sessions) is still theirs: the AI
            # must not accept or reject for them. Refuse cleanly.
            try:
                from game_classes import is_human_managed as _hm
                _partner_human = bool(_hm(partner))
            except Exception:
                _partner_human = False
            if _partner_human:
                self._mp_clear_proposal_waivers(proposal)
                return False, (
                    f"{partner.team_name}'s GM isn't connected, so the "
                    f"offer wasn't sent. Try again when they're back."), True
            # AI club: clear the partner's movement-clause vetoes the way the
            # AI deadline flow does (the player decides, same roll), then
            # evaluate the deal.
            try:
                for _v in te.trade_vetoes(partner, team, in_players, league):
                    _p = _v["player"]
                    _ok, _why = te.will_waive_ntc(_p, partner, team, league)
                    if not _ok:
                        self._mp_clear_proposal_waivers(proposal)
                        try:
                            self.mp_host.broadcast_chat(
                                f"Trade {team.team_name} -> {partner.team_name} "
                                f"died: {getattr(_p, 'full_name', 'player')} "
                                f"refused to waive ({_why}).")
                        except Exception:
                            _log.debug("suppressed in _mp_route_trade_offer", exc_info=True)
                        return False, (
                            f"{getattr(_p, 'full_name', 'A player')} refused "
                            f"to waive his clause -- deal is dead."), True
                    try:
                        _p.contract.ntc_waiver_for = team.team_name
                    except Exception:
                        _log.debug("suppressed in _mp_route_trade_offer", exc_info=True)
            except Exception:
                _log.debug("suppressed in _mp_route_trade_offer", exc_info=True)
            # AI clubs judge MP offers with the same brain as SP
            # (trade-exploit lane 2026-12-30): the old evaluate_trade
            # label check ("Fair deal"/"You overpay") had no quantity
            # tax, franchise pricing, cap/floor gates, or retention/
            # protection pricing -- six fringe bodies for a star
            # read as an overpay at face value and auto-accepted.
            try:
                _ret = {}
                for _pid, _pct in (proposal.get("retention")
                                   or {}).items():
                    for _p in out_players:
                        if str(getattr(_p, "id", "")) == str(_pid):
                            _ret[str(getattr(_p, "id", ""))] = \
                                float(_pct)
                resp = te.ai_consider_trade(
                    partner, out_players + out_picks,
                    in_players + in_picks, user_team=team,
                    retention=_ret or None,
                    pick_protection=proposal.get("pick_protection"))
                decision = getattr(resp, "decision", "reject")
                label = getattr(resp, "message", "") or decision
            except Exception:
                decision, label = "reject", ""
            if decision == "accept":
                ok, detail = self._mp_execute_mp_trade(proposal)
                return ok, detail, True
            self._mp_clear_proposal_waivers(proposal)
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {team.team_name} -> {partner.team_name} rejected "
                    f"({label or 'not fair value'}).")
            except Exception:
                _log.debug("suppressed in _mp_route_trade_offer", exc_info=True)
            return False, \
                f"{partner.team_name} rejected the offer ({label or 'value'}).", \
                True

    def _mp_answer_ai_offer(self, params, team, manager):
        """Answer an AI club's inbox trade offer: accept executes the deal,
        decline walks away. Runs the canonical negotiation machinery with
        the acting team swapped in as user_team (so inbox delivery and
        message-done marking address the right club), then restores. The
        trade deadline is enforced -- no post-deadline accepts."""
        import trade_negotiation as tn
        neg_id = str(params.get("negotiation_id", "") or "")
        decision = str(params.get("decision", "") or "")
        if decision not in ("accept", "decline"):
            return False, "Unknown decision."
        neg = tn.get_negotiation(self, neg_id)
        # Only an AI offer awaiting THIS side's answer is decidable:
        # is_open alone let a club "accept" its own outgoing offer
        # (awaiting_ai) and consume/expire it. Repeat/flip after a
        # decision is spent via the status leaving awaiting_user.
        if neg is None or getattr(neg, "status", "") != "awaiting_user" \
                or getattr(neg, "direction", "") != "incoming":
            return False, "That offer is no longer on the table."
        partner = tn.find_team(self, neg.partner_team_name)
        if partner is None:
            return False, "The other club is gone."
        # Ownership: the answering team must hold every user-side
        # asset, picks included -- the old roster-only subset check
        # was vacuous for picks-only / empty user sides, so any club
        # could decline (or accept) another club's offer.
        try:
            user_objs, missing_u = tn.resolve_assets(self, neg.user_assets)
            partner_objs, missing_p = tn.resolve_assets(
                self, neg.partner_assets)
        except Exception:
            user_objs, partner_objs = [], []
            missing_u, missing_p = ["?"], []
        if missing_u or missing_p:
            return False, "An asset changed clubs -- the offer is stale."
        import trade_engine as _te

        def _holds(_team, _objs):
            _org_ids = {str(getattr(p, "id", ""))
                        for _attr in ("roster", "ahl_roster",
                                      "prospects")
                        for p in (getattr(_team, _attr, None) or [])}
            _pick_ids = {
                str(getattr(pk, "id", ""))
                for _picks in (getattr(_team, "draft_picks", None)
                               or {}).values()
                for pk in (_picks or [])}
            return all(
                str(getattr(a, "id", "")) in
                (_pick_ids if _te._is_pick(a) else _org_ids)
                for a in _objs)
        if not _holds(team, user_objs) \
                or not _holds(partner, partner_objs):
            return False, "That offer wasn't made to your club."
        if not user_objs:
            # Nothing of the answering club's is in the deal, so asset
            # ownership cannot authorize: the canonical trade_offer
            # message in its inbox must name this negotiation.
            _msgs = getattr(getattr(team, "inbox", None),
                            "messages", None) or []
            if not any(
                    getattr(m, "action_type", None) == "trade_offer"
                    and not getattr(m, "action_done", False)
                    and str((getattr(m, "action_data", None) or {})
                            .get("negotiation_id", "")) == neg_id
                    for m in _msgs
                    if isinstance(getattr(m, "action_data", None),
                                  dict)):
                return False, "That offer wasn't made to your club."
        if decision == "accept":
            try:
                import trade_engine as te
                if not te.trades_allowed(
                        str(getattr(self, "current_date", "")),
                        getattr(self, "league", None)):
                    return False, "The trade deadline has passed."
            except Exception:
                _log.debug("suppressed in _mp_answer_ai_offer", exc_info=True)
        with self._mp_acting_as(team):
            if decision == "accept":
                ok = tn.accept_negotiation(self, neg.id)
            else:
                ok = tn.decline_negotiation(self, neg.id)
        if decision == "decline":
            return (True, "Walked away from the offer.") if ok else \
                (False, "That offer is no longer on the table.")
        return (True, "Deal accepted.") if ok else \
            (False, "The deal fell through -- see your inbox.")

    def _mp_answer_ntc_request(self, payload):
        """No-trade/no-movement waiver prompt: same choices as single-player
        (ask him / remove him / cancel for trades; ask him / keep him for
        waiver exposure).

        Native: route through _ui_notify; the UI layer shows the dialog
        and calls back via _mp_answer_ntc_request_choice.
        """
        self._ui_notify("mp_ntc_request", payload)

    def _mp_answer_ntc_request_choice(self, waiver_id, player_id, choice):
        """UI callback: send the player's NTC waiver answer to the host."""
        if choice not in ("ask", "remove", "cancel"):
            choice = "cancel"
        if self.mp_client is None:
            return
        try:
            self.mp_client.send_ntc_waiver_answer(
                player_id, choice, waiver_id=waiver_id)
        except Exception as e:
            self._mp_toast(f"Waiver answer failed: {e}")

    def _mp_begin_consent_flow(self, team, player, manager, kind="demote"):
        """Host-side NMC consent: stash the intent, ask the client's player
        via NTC_WAIVER_REQUEST (context="waivers"). kind="demote" runs the
        waiver-assignment on grant; kind="expose" only exposes him to the
        wire. Returns (True, status, no-broadcast) -- the mutation itself
        runs when the answer comes back in _mp_resolve_ntc_answer."""
        import uuid as _uuid
        waiver_id = _uuid.uuid4().hex[:10]
        session_id = self._mp_peer_session_for_team(team.team_name)
        if session_id is None:
            return False, "Could not reach your client."
        try:
            import trade_engine as te
            _kind, detail = te.clause_of(player) or ("NMC", "no-movement")
        except Exception:
            detail = "no-movement clause"
        self._mp_pending_ntc[waiver_id] = {
            "kind": kind,
            "team_id": team.team_name,
            "manager": manager,
            "player_id": str(getattr(player, "id", "")),
            "player_name": getattr(player, "full_name", "player"),
            "clause": detail,
        }
        try:
            self.mp_host.send_ntc_waiver_request(
                session_id, waiver_id, str(getattr(player, "id", "")),
                getattr(player, "full_name", "player"), detail,
                "the waiver wire", "waivers")
        except Exception:
            self._mp_pending_ntc.pop(waiver_id, None)
            return False, "Could not reach your client."
        return (True,
                f"{getattr(player, 'full_name', 'He')} has a no-movement "
                f"clause -- waiting on his answer.",
                False)

    def _mp_clear_proposal_waivers(self, proposal):
        """A dead deal spends nothing: clear one-transaction waivers."""
        for pid in proposal.get("players_out", []) or []:
            for tid in (proposal.get("proposer_team_id"),
                        proposal.get("partner_team_id")):
                team = self._mp_find_team(tid or "")
                p = self._mp_team_player(team, pid) if team else None
                if p is not None:
                    try:
                        p.contract.ntc_waiver_for = ""
                    except Exception:
                        _log.debug("suppressed in _mp_clear_proposal_waivers", exc_info=True)

    def _mp_continue_waiver_flow(self, waiver_id, pend, _drop):
        """Advance a waiver flow: next prompt, or route the offer when the
        last veto is cleared."""
        session_id = self._mp_peer_session_for_team(pend["team_id"])
        if not session_id:
            _drop("lost connection to proposer")
            return
        res = self._mp_send_next_waiver(waiver_id, session_id)
        # _mp_send_next_waiver either queued the next prompt (True, …)
        # or routed the finished offer; a routing failure kills the flow.
        ok = res[0] if isinstance(res, tuple) else False
        if not ok:
            detail = res[1] if isinstance(res, tuple) and len(res) > 1 \
                else "routing failed"
            _drop(detail)

    def _mp_execute_mp_trade(self, proposal):
        """Run a fully-cleared proposal through the canonical trade
        engine: clause preflight, cap validation, retention, asset moves."""
        import trade_engine as te
        # Event boundary: a deal proposed before the freeze but accepted
        # after it must still die here -- same as the SP deadline center.
        try:
            if not te.trades_allowed(str(getattr(self, "current_date", "")),
                                     getattr(self, "league", None)):
                self._mp_clear_proposal_waivers(proposal)
                return False, ("Trading is frozen right now "
                               "(trade freeze / deadline).")
        except Exception:
            _log.debug("suppressed in _mp_execute_mp_trade", exc_info=True)
        team = self._mp_find_team(proposal["proposer_team_id"])
        partner = self._mp_find_team(proposal["partner_team_id"])
        if team is None or partner is None:
            return False, "A club involved is gone."
        out_players = proposal.get("_out_players") or [
            self._mp_team_player(team, pid)
            for pid in proposal["players_out"]]
        in_players = proposal.get("_in_players") or [
            self._mp_team_player(partner, pid)
            for pid in proposal["players_in"]]
        out_picks = proposal.get("_out_picks") or [
            self._mp_team_pick(team, kid) for kid in proposal["picks_out"]]
        in_picks = proposal.get("_in_picks") or [
            self._mp_team_pick(partner, kid) for kid in proposal["picks_in"]]
        if any(p is None for p in out_players + in_players) or \
                any(k is None for k in out_picks + in_picks):
            self._mp_clear_proposal_waivers(proposal)
            return False, "An asset changed clubs -- re-propose."
        _all_ids = [str(getattr(a, "id", "") or id(a))
                    for a in out_players + in_players
                    + out_picks + in_picks]
        if len(set(_all_ids)) != len(_all_ids):
            self._mp_clear_proposal_waivers(proposal)
            return False, "Duplicate asset in the offer."
        # Pick protection rides on the pick objects themselves.
        for kid, prot in (proposal.get("pick_protection") or {}).items():
            for k in out_picks:
                if str(getattr(k, "id", "")) == str(kid):
                    try:
                        k.protection = prot
                    except Exception:
                        _log.debug("suppressed in _mp_execute_mp_trade", exc_info=True)
        retention = {}
        for pid, pct in (proposal.get("retention") or {}).items():
            for p in out_players + in_players:
                if str(getattr(p, "id", "")) == str(pid):
                    retention[str(getattr(p, "id", ""))] = float(pct)
        try:
            date_str = str(getattr(self, "current_date", ""))
        except Exception:
            date_str = ""
        try:
            result = te.execute_trade(
                team, partner, out_players + out_picks,
                in_players + in_picks, date_str=date_str,
                league=getattr(self, "league", None),
                board=getattr(self, "board", None),
                retention=retention or None, consented=True)
        except Exception as e:
            self._mp_clear_proposal_waivers(proposal)
            return False, f"Trade engine refused: {e}"
        _summary = str(getattr(result, "summary", result) or "")
        if _summary.startswith("BLOCKED"):
            self._mp_clear_proposal_waivers(proposal)
            reason = _summary[len("BLOCKED:"):].strip() or \
                "league office veto"
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {team.team_name} <-> {partner.team_name} "
                    f"BLOCKED: {reason}")
            except Exception:
                _log.debug("suppressed in _mp_execute_mp_trade", exc_info=True)
            return False, f"League office blocked it: {reason}"
        try:
            self.mp_host.broadcast_chat(
                f"TRADE: {team.team_name} <-> {partner.team_name} -- "
                f"{len(out_players)} players, {len(out_picks)} picks "
                f"each way. Done deal.")
        except Exception:
            _log.debug("suppressed in _mp_execute_mp_trade", exc_info=True)
        return True, "Trade completed."

    def _mp_resolve_demote_answer(self, pend, waiver_id, choice):
        """Resolve a demotion NMC consent: "ask" rolls the player's decision
        (context="waivers", like single-player); anything else keeps him
        on the roster. The demotion itself only ever runs here, on the
        host, after a granted answer."""
        import trade_engine as te
        self._mp_pending_ntc.pop(waiver_id, None)
        team = self._mp_find_team(pend.get("team_id", ""))
        name = pend.get("player_name", "The player")
        if team is None:
            return
        player = self._mp_team_player(team, pend.get("player_id", ""))
        if player is None:
            try:
                self.mp_host.broadcast_chat(
                    f"{name} moved clubs while his waiver answer was "
                    f"pending -- demotion cancelled.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_demote_answer", exc_info=True)
            return
        if choice != "ask":
            try:
                self.mp_host.broadcast_chat(
                    f"{name} stays on the roster "
                    f"({pend.get('manager', 'his GM')} didn't ask him to "
                    f"waive his {pend.get('clause', 'no-movement clause')}).")
            except Exception:
                _log.debug("suppressed in _mp_resolve_demote_answer", exc_info=True)
            return
        try:
            league = getattr(self, "league", None)
            granted, why = te.will_waive_ntc(player, team, None, league,
                                             context="waivers")
        except Exception as e:
            granted, why = False, str(e)
        if not granted:
            try:
                self.mp_host.broadcast_chat(
                    f"{name} refused to waive his "
                    f"{pend.get('clause', 'no-movement clause')} ({why}) -- "
                    f"he stays on the roster.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_demote_answer", exc_info=True)
            return
        try:
            self.mp_host.broadcast_chat(
                f"{name} agreed to be exposed on waivers ({why}).")
        except Exception:
            _log.debug("suppressed in _mp_resolve_demote_answer", exc_info=True)
        ok, detail = self._mp_demote_player(team, player)
        if not ok:
            try:
                self.mp_host.broadcast_chat(
                    f"Demotion failed after the waiver was granted: "
                    f"{detail}")
            except Exception:
                _log.debug("suppressed in _mp_resolve_demote_answer", exc_info=True)

    def _mp_resolve_expose_answer(self, pend, waiver_id, choice):
        """Resolve a wire-exposure NMC consent: "ask" rolls the player's
        decision (context="waivers", like single-player); anything else
        keeps him off the wire. The exposure itself only ever runs here,
        on the host, after a granted answer."""
        import trade_engine as te
        self._mp_pending_ntc.pop(waiver_id, None)
        team = self._mp_find_team(pend.get("team_id", ""))
        name = pend.get("player_name", "The player")
        if team is None:
            return
        player = self._mp_team_player(team, pend.get("player_id", ""))
        if player is None:
            try:
                self.mp_host.broadcast_chat(
                    f"{name} moved clubs while his waiver answer was "
                    f"pending -- exposure cancelled.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_expose_answer", exc_info=True)
            return
        if choice != "ask":
            try:
                self.mp_host.broadcast_chat(
                    f"{name} stays off the wire "
                    f"({pend.get('manager', 'his GM')} didn't ask him to "
                    f"waive his {pend.get('clause', 'no-movement clause')}).")
            except Exception:
                _log.debug("suppressed in _mp_resolve_expose_answer", exc_info=True)
            return
        try:
            league = getattr(self, "league", None)
            granted, why = te.will_waive_ntc(player, team, None, league,
                                             context="waivers")
        except Exception as e:
            granted, why = False, str(e)
        if not granted:
            try:
                self.mp_host.broadcast_chat(
                    f"{name} refused to waive his "
                    f"{pend.get('clause', 'no-movement clause')} ({why}) -- "
                    f"he stays off the wire.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_expose_answer", exc_info=True)
            return
        try:
            self.mp_host.broadcast_chat(
                f"{name} agreed to be exposed on waivers ({why}).")
        except Exception:
            _log.debug("suppressed in _mp_resolve_expose_answer", exc_info=True)
        ok, detail = self._mp_apply_waiver_exposure(team, player)
        if not ok:
            try:
                self.mp_host.broadcast_chat(
                    f"Exposure failed after the waiver was granted: "
                    f"{detail}")
            except Exception:
                _log.debug("suppressed in _mp_resolve_expose_answer", exc_info=True)

    def _mp_resolve_ntc_answer(self, payload):
        """Host-side NTC_WAIVER_ANSWER: ask/remove/cancel.

        kind="trade": for one veto, then continue the waiver flow or route
        the (possibly trimmed) proposal.
        kind="demote": the player's answer to a waiver-exposure request --
        on "ask"-granted the demotion runs, anything else keeps him on
        the roster.
        """
        import trade_engine as te
        waiver_id = payload.get("waiver_id", "")
        choice = payload.get("choice", "cancel")
        pend = self._mp_pending_ntc.get(waiver_id)
        if pend is None:
            return
        if pend.get("kind", "trade") == "demote":
            self._mp_resolve_demote_answer(pend, waiver_id, choice)
            return
        if pend.get("kind") == "expose":
            self._mp_resolve_expose_answer(pend, waiver_id, choice)
            return
        proposal = pend["proposal"]
        vetoes = pend["vetoes"]
        if pend["veto_idx"] >= len(vetoes):
            self._mp_pending_ntc.pop(waiver_id, None)
            return
        v = vetoes[pend["veto_idx"]]
        team = self._mp_find_team(pend["team_id"])
        partner = self._mp_find_team(pend["partner_id"])
        session_id = self._mp_peer_session_for_team(pend["team_id"])

        def _drop(msg):
            self._mp_pending_ntc.pop(waiver_id, None)
            self._mp_clear_proposal_waivers(proposal)
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {proposal['proposer_team_id']} -> "
                    f"{proposal['partner_team_id']} died: {msg}")
            except Exception:
                _log.debug("suppressed in _mp_resolve_ntc_answer", exc_info=True)

        if team is None or partner is None:
            _drop("a club is gone")
            return
        if choice == "cancel":
            _drop(f"{proposal['manager']} cancelled")
            return
        if choice == "remove":
            pid = v["player_id"]
            if pid in proposal["players_out"]:
                proposal["players_out"].remove(pid)
            proposal["retention"].pop(pid, None)
            if not proposal["players_out"] and not proposal["picks_out"]:
                _drop("nothing left to offer")
                return
            pend["veto_idx"] += 1
            self._mp_continue_waiver_flow(waiver_id, pend, _drop)
            return
        # choice == "ask": the player decides, same roll as single-player.
        player = self._mp_team_player(team, v["player_id"])
        if player is None:
            _drop("player moved clubs mid-negotiation")
            return
        try:
            league = getattr(self, "league", None)
            granted, why = te.will_waive_ntc(player, team, partner, league)
        except Exception as e:
            granted, why = False, str(e)
        if granted:
            try:
                player.contract.ntc_waiver_for = partner.team_name
            except Exception:
                _log.debug("suppressed in _mp_resolve_ntc_answer", exc_info=True)
            try:
                self.mp_host.broadcast_chat(
                    f"{v['player_name']} waived his {v['clause']} for a move "
                    f"to {partner.team_name}.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_ntc_answer", exc_info=True)
            pend["veto_idx"] += 1
            self._mp_continue_waiver_flow(waiver_id, pend, _drop)
        else:
            _drop(f"{v['player_name']} refused to waive ({why})")

    def _mp_resolve_trade_response(self, payload):
        """Host-side TRADE_RESPONSE: the other human answered an offer."""
        import trade_engine as te
        offer_id = payload.get("offer_id", "")
        decision = payload.get("decision", "")
        proposal = self._mp_pending_offers.pop(offer_id, None)
        if proposal is None:
            return
        team = self._mp_find_team(proposal["proposer_team_id"])
        partner = self._mp_find_team(proposal["partner_team_id"])
        if team is None or partner is None:
            return
        if decision != "accept":
            self._mp_clear_proposal_waivers(proposal)
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {team.team_name} -> {partner.team_name} "
                    f"rejected by {payload.get('manager', '?')}.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)
            return
        # Accepted: the partner's clause players get asked now -- the
        # partner GM "asks him" by accepting, same roll as single-player.
        league = getattr(self, "league", None)
        in_players = [self._mp_team_player(partner, pid)
                      for pid in proposal["players_in"]]
        if any(p is None for p in in_players):
            self._mp_clear_proposal_waivers(proposal)
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {team.team_name} -> {partner.team_name} died: "
                    f"an asset moved clubs.")
            except Exception:
                _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)
            return
        try:
            for _v in te.trade_vetoes(partner, team, in_players, league):
                _p = _v["player"]
                _ok, _why = te.will_waive_ntc(_p, partner, team, league)
                if not _ok:
                    self._mp_clear_proposal_waivers(proposal)
                    try:
                        self.mp_host.broadcast_chat(
                            f"Trade {team.team_name} -> {partner.team_name} "
                            f"died: {getattr(_p, 'full_name', 'player')} "
                            f"refused to waive ({_why}).")
                    except Exception:
                        _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)
                    return
                try:
                    _p.contract.ntc_waiver_for = team.team_name
                except Exception:
                    _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)
        except Exception:
            _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)
        proposal["_in_players"] = in_players
        ok, detail = self._mp_execute_mp_trade(proposal)
        if not ok:
            try:
                self.mp_host.broadcast_chat(
                    f"Trade {team.team_name} -> {partner.team_name} "
                    f"failed: {detail}")
            except Exception:
                _log.debug("suppressed in _mp_resolve_trade_response", exc_info=True)

    def _mp_send_next_waiver(self, waiver_id, session_id):
        pend = self._mp_pending_ntc.get(waiver_id)
        if pend is None:
            return False, "Waiver flow expired."
        vetoes = pend["vetoes"]
        if pend["veto_idx"] >= len(vetoes):
            proposal = self._mp_pending_ntc.pop(waiver_id)["proposal"]
            return self._mp_route_trade_offer(proposal)
        v = vetoes[pend["veto_idx"]]
        try:
            self.mp_host.send_ntc_waiver_request(
                session_id, waiver_id, v["player_id"], v["player_name"],
                v["clause"], v["dest"], "trade")
        except Exception:
            self._mp_pending_ntc.pop(waiver_id, None)
            return False, "Could not reach your client."
        return (True,
                f"{v['player_name']} has a {v['clause']} -- "
                f"waiting on your call (ask him / remove / cancel).",
                False)

    def _mp_set_trade_block(self, params, team, manager):
        """Set the club's trade block on the league-level registry
        (trade_market.trade_blocks) -- the signal AI GMs read when
        shopping for deals. Only NHL-roster players are accepted."""
        ids = params.get("player_ids") or []
        if not isinstance(ids, list):
            return False, "Malformed trade block."
        try:
            import trade_market as _tm
            blocks = _tm.get_trade_blocks(getattr(self, "league", None))
        except Exception:
            return False, "Trade market isn't available."
        roster = list(getattr(team, "roster", None) or [])
        valid = []
        for pid in ids:
            pl = self._mp_team_player(team, pid)
            if pl is not None and pl in roster:
                # Raw ids, exactly like refresh_trade_blocks stores them:
                # the registry is indexed and resolved by int player.id.
                valid.append(getattr(pl, "id", ""))
        blocks[team.team_name] = valid
        if valid:
            return True, f"Trade block updated ({len(valid)} players)."
        return True, "Trade block cleared."

    def _mp_show_trade_offer(self, payload):
        """Human-to-human trade offer from another manager.

        Native: route through _ui_notify; the UI layer shows the
        Accept/Reject dialog and calls back via _mp_answer_trade_offer.
        """
        self._ui_notify("mp_trade_offer", payload)

    def _mp_answer_trade_offer(self, offer_id, decision):
        """UI callback: answer a human-to-human trade offer."""
        if decision not in ("accept", "reject"):
            return
        if self.mp_client is None:
            if getattr(self, "mp_host", None) is not None:
                self._mp_resolve_trade_response({
                    "offer_id": offer_id, "decision": decision,
                    "manager": getattr(self.mp_host, "host_name", "the host")})
                self.mp_host.broadcast_state_async("trade answered")
            return
        try:
            self.mp_client.send_trade_response(offer_id, decision)
        except Exception as e:
            self._mp_toast(f"Trade answer failed: {e}")

    def _mp_offer_to_host(self, proposal, team, partner, out_players,
                          in_players, out_picks, in_picks):
        """The proposal targets the host's own club: it waits like an offer
        to any other person, and the host answers it on screen
        (_mp_answer_trade_offer)."""
        import uuid
        offer_id = uuid.uuid4().hex[:10]
        self._mp_pending_offers[offer_id] = proposal
        self._mp_show_trade_offer({
            "offer_id": offer_id,
            "from_team": team.team_name,
            "from_manager": proposal["manager"],
            "offer": self._mp_serialize_offer(
                proposal, out_players, in_players, out_picks, in_picks)})
        return (True, f"Offer sent to {partner.team_name} -- awaiting their "
                      f"answer.", False)

    def _mp_serialize_offer(self, proposal, out_players, in_players,
                            out_picks, in_picks):
        import trade_engine as te

        def _p(p):
            kind = ""
            try:
                kind = (te.clause_of(p) or ("", ""))[0] or ""
            except Exception:
                _log.debug("suppressed in _mp_serialize_offer", exc_info=True)
            pos = getattr(getattr(p, "primary_position", None), "value",
                          "?")
            return {"id": str(getattr(p, "id", "")),
                    "name": getattr(p, "full_name", "?"),
                    "pos": pos,
                    "ovr": int(p.overall_rating()),
                    "salary": int(getattr(getattr(p, "contract", None),
                                          "salary", 0) or 0),
                    "clause": kind}

        def _k(k):
            return {"id": str(getattr(k, "id", "")),
                    "desc": (f"{getattr(k, 'year', '?')} "
                             f"Round {getattr(k, 'round', '?')} "
                             f"({getattr(k, 'original_team', '')})")}

        return {"players_out": [_p(p) for p in out_players],
                "players_in": [_p(p) for p in in_players],
                "picks_out": [_k(k) for k in out_picks],
                "picks_in": [_k(k) for k in in_picks],
                "retention": dict(proposal.get("retention") or {}),
                "pick_protection": dict(proposal.get("pick_protection")
                                        or {})}
