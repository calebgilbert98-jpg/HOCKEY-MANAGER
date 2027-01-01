# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Multiplayer host/client handlers for GameManager (Item 10 extract).

Moved verbatim from game_manager.GameManager (92 ``_mp_*`` methods,
2026-12-29 delete-debt slice) so the domain module can shrink and the
MP surface can be audited on its own. ``GameManager`` inherits
``MultiplayerMixin``; method bodies, names and ``self`` contract are
unchanged. The one behavioural change: silent ``except: pass`` in the
moved code now logs at debug with traceback (fail-loud, not fail-hard:
MP probe paths must not crash a live session, but they may no longer
swallow errors invisibly). Guard: tests/test_item10_delete_debt.py
asserts zero except-pass in this module.

``_mp_is_claimed`` is ported from the legacy Tk HockeyManagerGUI
(archive/legacy_tk_2026-12-29/main.py) -- it was the only handler the
mp_adversarial chaos suite bound that GameManager lacked.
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
    (Moved from game_manager.py; re-exported there for compatibility.)"""
    try:
        from waiver_logic import is_waiver_eligible
        return bool(is_waiver_eligible(player))
    except Exception:
        _log.debug("waiver-eligibility probe failed; assuming waivers",
                   exc_info=True)
        return True


def other_human_clubs(league, user_team):
    """Every human-run club except the local user's: the multiplayer
    clients' clubs, stamped human on the host's canonical teams. Mail
    that the host's user gets (event days, the April expiring-contract
    reminder) must reach these clubs too. Single player: []."""
    try:
        from game_classes import is_human_managed
        teams = list(getattr(league, "teams", None) or [])
    except Exception:
        _log.debug("human-club probe failed", exc_info=True)
        return []
    out = []
    for team in teams:
        if team is user_team:
            continue
        try:
            if is_human_managed(team):
                out.append(team)
        except Exception:
            _log.debug("human-club probe failed", exc_info=True)
    return out


class MultiplayerMixin:
    """Host/client multiplayer handlers; mixed into GameManager."""

    def _mp_is_claimed(self, team):
        """True when `team` is human-managed by a remote MP peer (not the
        local user). Ported from legacy HockeyManagerGUI._mp_is_claimed."""
        try:
            import game_classes as _gc
            if _gc.is_human_managed(team) \
                    and not bool(getattr(team, "is_user_team", False)):
                return True
        except Exception:
            _log.debug("mp_is_claimed probe failed", exc_info=True)
        return False

    def _mp_client_mode(self):
        """True when running as a multiplayer client (not host)."""
        return getattr(self, 'mp_client', None) is not None \
            and getattr(self, 'mp_host', None) is None

    def _mp_toast(self, msg):
        """Show multiplayer toast. UI subclasses override."""
        self._ui_notify("info", msg)

    def _mp_refresh_continue_ui(self, *args, **kwargs):
        """Refresh MP continue UI. UI subclasses override."""
        self._ui_notify("mp_refresh")

    def _mp_toggle_host_ready(self):
        """Toggle host ready state. UI subclasses override."""
        self._ui_notify("mp_host_ready_toggle")

    #: The host's own Ready switch.
    _mp_host_ready = False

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

    def _mp_find_team(self, team_id):
            try:
                for t in self.league.teams:
                    if getattr(t, 'team_name', '') == team_id:
                        return t
            except Exception:
                _log.debug("suppressed in _mp_find_team", exc_info=True)
            return None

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

    def _mp_team_pick(self, team, pick_id):
            """Find a draft pick owned by a team by pick id."""
            pid = str(pick_id or "")
            try:
                for picks in (getattr(team, "draft_picks", None) or {}).values():
                    for pk in picks or []:
                        if str(getattr(pk, "id", "")) == pid:
                            return pk
            except Exception:
                _log.debug("suppressed in _mp_team_pick", exc_info=True)
            return None

    def _mp_team_player(self, team, player_id):
            """Find a player on a team's roster / AHL / prospects by id."""
            pid = str(player_id or "")
            for attr in ("roster", "ahl_roster", "prospects"):
                for p in getattr(team, attr, None) or []:
                    if str(getattr(p, "id", "")) == pid:
                        return p
            return None

    def _mp_set_season_goal(self, params, team, manager):
        import season_goals as _sg
        return _sg.apply_season_goal_action(
            team, params, on_date=getattr(self, "current_date", None))

    def _mp_set_offseason_program(self, params, team, manager):
        import offseason_programs as _osp
        return _osp.apply_offseason_action(
            team, params, on_date=getattr(self, "current_date", None))

    def _mp_on_spectator_event(self, payload):
        """Render one host spectator batch (watch/inbox minimal):
        bounded in-memory log for the watch screen + a news line
        (inbox/news feed) + toast with the final score. A signed
        gap notice flags resync instead of hanging."""
        try:
            payload = payload or {}
            log = getattr(self, "spectator_log", None)
            if not isinstance(log, list):
                log = self.spectator_log = []
            log.append(payload)
            del log[:-100]
            if payload.get("kind") == "spectator_gap" or \
                    payload.get("needs_resync"):
                self._mp_toast("Spectator feed gap -- resyncing "
                               "league state from host.")
                _c = getattr(self, "mp_client", None)
                if _c is not None:
                    try:
                        _c.request_state()
                    except Exception:
                        _log.debug("suppressed in _mp_on_spectator_event", exc_info=True)
                return
            meta = payload.get("meta") or {}
            away, home = meta.get("away"), meta.get("home")
            if away and home and meta.get("home_score") is not None:
                line = (f"{away} {meta.get('away_score')} @ "
                        f"{home} {meta.get('home_score')}")
                if meta.get("shootout"):
                    line += " (SO)"
                elif meta.get("overtime"):
                    line += " (OT)"
                try:
                    self.add_news(f"Final: {line}")
                except Exception:
                    _log.debug("suppressed in _mp_on_spectator_event", exc_info=True)
                self._mp_toast(f"Final: {line}")
        except Exception:
            _log.debug("suppressed in _mp_on_spectator_event", exc_info=True)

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

    def _mp_draft_pick(self, params, team, manager):
        """Answer the draft clock: validate the prospect is still
        available; the DraftView's wait loop executes the pick on the
        main thread."""
        st = getattr(self, "_mp_draft_clock", None)
        if not st or st.get("done"):
            return False, "No pick is waiting on you.", True
        if st.get("team_id") != team.team_name:
            return False, "It's not your pick.", True
        pid = str(params.get("player_id", "") or "")
        if params.get("clock_id") != st.get("clock_id"):
            return False, "That clock expired -- wait for the next one.", \
                True
        # Double-submit guard: the first registered pick is final. A
        # retry/dupe arriving after the pick is locked must not overwrite
        # it (adversarial sweep 2026-10-05).
        if st.get("pick_id"):
            return False, "Your pick is already registered.", True
        prospect = None
        try:
            for p in getattr(getattr(self, "league", None),
                             "draft_prospects", None) or []:
                if str(getattr(p, "id", "")) == pid:
                    prospect = p
                    break
        except Exception:
            _log.debug("suppressed in _mp_draft_pick", exc_info=True)
        if prospect is None:
            return False, "That prospect is already drafted.", True
        st["pick_id"] = pid
        return True, \
            f"Pick registered: {getattr(prospect, 'full_name', '?')}.", False

    def _mp_draft_pick_window(self, *, title, players, board, my_team_id,
                              clock_id, action_name, answer_attr,
                              expire_toast, draft_button_text,
                              extra_columns=()):
        """Shared pick UI for MP draft clocks.

        Native: route through _ui_notify; the UI layer shows the picker
        and calls back via _mp_answer_draft_clock.
        """
        setattr(self, answer_attr,
                {"clock_id": clock_id, "answered": False})
        self._ui_notify("mp_draft_clock", {
            "title": title,
            "players": players,
            "board": board or [],
            "my_team_id": my_team_id,
            "clock_id": clock_id,
            "action_name": action_name,
            "answer_attr": answer_attr,
            "expire_toast": expire_toast,
            "draft_button_text": draft_button_text,
        })

    def _mp_answer_draft_clock(self, clock_id, action_name, answer_attr,
                               team_id, player_id):
        """UI callback: send a draft pick answer to the host."""
        guard = getattr(self, answer_attr, None) or {}
        if guard.get("answered"):
            return
        if guard.get("clock_id") != clock_id:
            return
        guard["answered"] = True
        if self.mp_client is None:
            return
        try:
            self.mp_client.send_action(action_name, {
                "team_id": team_id,
                "clock_id": clock_id,
                "player_id": player_id,
            })
        except Exception as e:
            self._mp_toast(f"Draft pick failed: {e}")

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

    def _mp_evaluate_advance_gate(self, why=""):
        """Broadcast ADVANCE_STATUS; fire the day's advance when all active
        managers (host included) are ready. Main thread only."""
        host = getattr(self, 'mp_host', None)
        if host is None:
            return
        if host.snapshot_busy:
            # A snapshot worker is serializing: nobody may mutate game
            # objects. Re-evaluate when it finishes (snapshot_done).
            self._mp_gate_pending = True
            try:
                host.broadcast_advance_status(self._mp_host_ready)
            except Exception:
                _log.debug("suppressed in _mp_evaluate_advance_gate", exc_info=True)
            self._mp_refresh_continue_ui()
            return
        try:
            payload = host.broadcast_advance_status(self._mp_host_ready)
        except Exception as e:
            print(f"Advance gate broadcast failed (non-fatal): {e}")
            return
        self._mp_refresh_continue_ui(payload)
        if payload.get("all_ready"):
            self._mp_fire_authorized_advance()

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
        try:
            accepted = bool(player.negotiate_contract(
                salary + _clause_val_ex, years))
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

    def _mp_fantasy_draft_pick(self, params, team, manager):
        """Client's live fantasy-draft pick: validate the clock, the turn,
        and availability, then commit and resume the draft."""
        import uuid as _uuid  # noqa (kept for symmetry; unused)
        dm = getattr(self, "_mp_fantasy_dm", None)
        st = getattr(self, "_mp_fantasy_clock", None)
        if dm is None or st is None or st.get("done"):
            return False, "No fantasy pick is waiting on you."
        if str(params.get("clock_id", "") or "") != str(
                st.get("clock_id", "")):
            return False, "Stale draft clock."
        if getattr(team, "team_name", "") != st.get("team_name", ""):
            return False, "It's not your club's pick."
        pick = dm.get_current_pick()
        if pick is None or getattr(
                getattr(pick, "team", None), "team_name", "") != \
                st.get("team_name", ""):
            return False, "The draft moved on."
        pid = str(params.get("player_id", "") or "")
        try:
            available = {str(getattr(p, "id", "")): p
                         for p in (dm.get_available_players() or [])}
        except Exception:
            available = {}
        player = available.get(pid)
        if player is None:
            return False, "That player is already drafted."
        # Same cap/quota legality as single-player human picks,
        # checked BEFORE the clock is consumed so a blocked pick
        # can be retried with a legal player.
        try:
            _legal, _why = dm.pick_legality(pick.team, player)
        except Exception:
            _legal, _why = True, ""
        if not _legal:
            return False, _why
        try:
            ok = dm.make_pick(player, enforce_legality=True)
        except Exception as e:
            return False, f"Pick failed: {e}"
        if not ok:
            return False, "Pick didn't commit."
        st["done"] = True   # only now: a refused pick keeps the clock
        try:
            dm.assign_drafted_player(pick.team, player)
        except Exception:
            _log.debug("suppressed in _mp_fantasy_draft_pick", exc_info=True)
        try:
            if getattr(self, "mp_host", None) is not None:
                self.mp_host.broadcast_draft_update(
                    "fantasy", int(st.get("overall", 0) or 0),
                    int(dm.get_current_round() or 0) if hasattr(
                        dm, "get_current_round") else 0,
                    str(getattr(getattr(pick, "team", None),
                                "team_name", "") or ""),
                    str(getattr(player, "full_name", "?") or "?"))
        except Exception:
            _log.debug("suppressed in _mp_fantasy_draft_pick", exc_info=True)
        view = getattr(self, "_mp_fantasy_view", None)
        if view is not None:
            try:
                self._mp_resume_fantasy_draft(view)
            except Exception:
                _log.debug("suppressed in _mp_fantasy_draft_pick", exc_info=True)
        return True, (f"Drafted {getattr(player, 'full_name', '?')} "
                      f"(#{st.get('overall', '?')}).")

    @staticmethod
    def _mp_resume_fantasy_draft(view):
        if hasattr(view, "after"):
            view.after(200, view.continue_auto_draft)
        else:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(200, view.continue_auto_draft)

    def _mp_find_free_agent(self, player_id):
        pid = str(player_id or "")
        try:
            for p in self.free_agents or []:
                if str(getattr(p, "id", "")) == pid:
                    return p
        except Exception:
            _log.debug("suppressed in _mp_find_free_agent", exc_info=True)
        return None

    def _mp_find_inbox_msg(self, team, message_id):
        """Find a message by id in the team's canonical inbox."""
        try:
            msgs = getattr(getattr(team, "inbox", None),
                           "messages", None) or []
            return next((m for m in msgs
                         if str(getattr(m, "id", ""))
                         == str(message_id or "")), None)
        except Exception:
            return None

    def _mp_fire_authorized_advance(self):
        """Run the real day advance exactly once, through the normal
        simulate_day() path (blockers still apply)."""
        self._mp_advance_authorized = True
        # Detect whether the advance was actually consumed: a normal day
        # moves current_date; a deadline-day tick moves the trade-deadline
        # clock instead (no announce_day there). A blocker refuses both --
        # in that case every manager's vote stands and the cycle is NOT
        # reset (the host just re-readies once the blocker clears).
        _before_date = getattr(self, 'current_date', None)
        try:
            _before_clock = dict(
                getattr(getattr(self, 'game_manager', None),
                        'deadline_clock', None) or {})
        except Exception:
            _before_clock = {}
        try:
            self.simulate_day()
        finally:
            self._mp_advance_authorized = False
            try:
                _after_clock = dict(
                    getattr(getattr(self, 'game_manager', None),
                            'deadline_clock', None) or {})
            except Exception:
                _after_clock = {}
            _consumed = (getattr(self, 'current_date', None) != _before_date
                         or _after_clock != _before_clock)
            # New cycle: everyone must ready up again for the next advance.
            self._mp_host_ready = False
            self._mp_gate_pending = False
            if _consumed:
                # The host's per-client ready set must reset here too --
                # deadline 30-minute ticks never reach announce_day(), so
                # without this a client's old vote would linger and the
                # next tick could fire on the host's vote alone.
                try:
                    self.mp_host.reset_advance_cycle()
                except Exception:
                    _log.debug("suppressed in _mp_fire_authorized_advance", exc_info=True)
            try:
                payload = self.mp_host.broadcast_advance_status(False)
            except Exception:
                payload = None
            self._mp_refresh_continue_ui(payload)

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

    def _mp_force_inbox_done(self, team, message_id):
        """Mark a single-decision inbox message done (offer sheets,
        trade alts, arbitration -- one answer closes the message)."""
        try:
            msg = self._mp_find_inbox_msg(team, message_id)
            if msg is not None:
                msg.action_done = True
        except Exception:
            _log.debug("suppressed in _mp_force_inbox_done", exc_info=True)

    # -- MP host inbox one-shot claims --------------------------------
    # Mirror of the SP guards in game_manager (claim-before-effect on
    # persisted action_done / action_data decided), scoped to the
    # ACTING club's canonical inbox: on the host, user_team is the
    # host's own club, so the SP helpers would read/retire the wrong
    # inbox. The message is the authorization -- a decision with no
    # live canonical message of the right type in the acting club's
    # inbox spends nothing and mutates nothing, so a replayed or
    # flipped wire action (accept-then-walk, qualify-then-non-tender,
    # duplicate copies, double-clicks) cannot re-fire its effect.
    def _mp_inbox_copies(self, team, message):
        """Duplicate copies of this decision in the acting inbox."""
        try:
            msgs = list(getattr(getattr(team, "inbox", None),
                                "messages", None) or [])
        except Exception:
            return []
        key = self._inbox_identity(message)
        return [m for m in msgs
                if m is not message
                and self._inbox_identity(m) == key]

    def _mp_claim_inbox_single(self, team, message_id, action_type):
        """Claim a single-decision message before any effect runs.

        Returns the claimed message (action_done persisted + duplicate
        copies retired), or None when there is no such live message
        in the acting club's inbox or it was already decided."""
        msg = self._mp_find_inbox_msg(team, message_id)
        if msg is None \
                or getattr(msg, "action_type", None) != action_type \
                or getattr(msg, "action_done", False):
            return None
        msg.action_done = True
        for copy_msg in self._mp_inbox_copies(team, msg):
            try:
                copy_msg.action_done = True
            except Exception:
                _log.debug("suppressed in _mp_claim_inbox_single",
                           exc_info=True)
        return msg

    def _mp_claim_inbox_card(self, team, message_id, action_type, key,
                             value, items_key="cards",
                             id_key="player_id"):
        """Claim one card of a multi-card decision before any effect.

        Team-scoped mirror of GameManager._claim_inbox_card: returns
        the claimed message, or None when the message is missing /
        wrong type / done, the card is already decided, or the id is
        not one the message actually named. decided is recorded and
        synced to duplicate copies before the caller runs its effect,
        so a crash/reload mid-effect cannot re-arm the card."""
        msg = self._mp_find_inbox_msg(team, message_id)
        if msg is None \
                or getattr(msg, "action_type", None) != action_type \
                or getattr(msg, "action_done", False):
            return None
        data = getattr(msg, "action_data", None) or {}
        if not isinstance(data, dict):
            return None
        items = data.get(items_key) or []
        offered = {str(c.get(id_key)) for c in items
                   if isinstance(c, dict)}
        if str(key) not in offered:
            return None
        decided = data.get("decided") or {}
        if not isinstance(decided, dict):
            decided = {}
        if str(key) in decided:
            return None
        decided[str(key)] = value
        data["decided"] = decided
        msg.action_data = data
        if items and len(decided) >= len(items):
            msg.action_done = True
        for copy_msg in self._mp_inbox_copies(team, msg):
            try:
                cdata = getattr(copy_msg, "action_data", None) or {}
                if not isinstance(cdata, dict):
                    continue
                cdecided = cdata.get("decided") or {}
                if not isinstance(cdecided, dict):
                    cdecided = {}
                cdecided.setdefault(str(key), value)
                cdata["decided"] = cdecided
                copy_msg.action_data = cdata
                citems = cdata.get(items_key) or []
                if citems and len(cdecided) >= len(citems):
                    copy_msg.action_done = True
            except Exception:
                _log.debug("suppressed in _mp_claim_inbox_card",
                           exc_info=True)
        return msg

    def _mp_inbox_decision_spent(self, team, message_id, action_type):
        """True when a named message exists but is already spent (or
        is not this decision at all). For decisions that must NOT be
        claimed before their effect (offer-sheet match: a cap-refused
        match deliberately leaves the choice open, SP parity) -- the
        primitive's pending-message search is the one-shot there, and
        this only stops a spent named copy from reaching a duplicate
        that a sync divergence left pending."""
        if not str(message_id or ""):
            return False
        msg = self._mp_find_inbox_msg(team, message_id)
        return msg is not None and (
            getattr(msg, "action_type", None) != action_type
            or bool(getattr(msg, "action_done", False)))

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

    def _mp_host_mode(self):
        return getattr(self, 'mp_host', None) is not None

    @staticmethod
    def _mp_is_goalie(player):
        # Item 10: the GameManager port had lost @staticmethod (legacy
        # GUI has it), so every MP set_lines/set_captaincy call raised
        # TypeError. Found by rebinding mp_adversarial to live handlers.
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(player)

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
        # 4. Player willingness.
        try:
            import player_decision as _pd
            willing, _appeal, reasons = _pd.player_accepts_offer_sheet(
                player, team, aav, years, original_team,
                league=league, app=self, rng=getattr(self, "_rng", None))
        except Exception:
            _log.warning("offer-sheet decision failed", exc_info=True)
            return False, "His camp couldn't be reached -- try again."
        if not willing:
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

    def _mp_on_draft_update(self, payload):
        """Spectator feed: a draft pick was committed on the host.
        Toast it and refresh an open draft view so remote managers and
        spectators see progress without waiting for a full STATE_SYNC."""
        try:
            _draft = str(payload.get("draft", "") or "")
            _ov = payload.get("overall", 0)
            _team = str(payload.get("team_id", "") or "?")
            _player = str(payload.get("player_name", "") or "?")
            self._mp_toast(
                f"Draft pick #{_ov}: {_team} selects {_player}.")
            if _draft == "fantasy":
                view = getattr(self, "_mp_fantasy_view", None)
                if view is not None:
                    try:
                        self._mp_resume_fantasy_draft(view)
                    except Exception:
                        _log.debug("suppressed in _mp_on_draft_update", exc_info=True)
            elif _draft == "entry":
                try:
                    self.update_all_views()
                except Exception:
                    _log.debug("suppressed in _mp_on_draft_update", exc_info=True)
        except Exception:
            _log.debug("suppressed in _mp_on_draft_update", exc_info=True)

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
                granted, headline, body = board.request_patience(today)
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

    def _mp_peer_session_for_team(self, team_id):
        """session_id of the client managing team_id, or None."""
        try:
            peer = self.mp_host.find_peer_by_team(team_id)
            return getattr(peer, "session_id", None)
        except Exception:
            return None

    def _mp_pick_player_age(self, player):
        try:
            return int(getattr(player, "age", 0) or 0)
        except Exception:
            return 0

    def _mp_pick_player_ovr(self, player, ctx=None):
        try:
            if ctx is not None:
                from player_views import column_sort
                v = column_sort("ovr", player, ctx)
                if v is not None:
                    return int(float(v))
        except Exception:
            _log.debug("suppressed in _mp_pick_player_ovr", exc_info=True)
        try:
            return int(float(
                getattr(player, "overall_rating", lambda: 50)() or 50))
        except Exception:
            return 50

    def _mp_pick_player_pos(self, player):
        try:
            return str(getattr(
                getattr(player, "primary_position", None), "value", "?"))
        except Exception:
            return "?"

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

    def _mp_promote_to_host(self):
        """Take over as host from the client's last synced checkpoint.

        Loads saves/checkpoints/client_last_sync.hm into the full game
        state, then starts a MultiplayerHost on the same port so the
        session continues. The promoting client becomes the host and keeps
        managing their claimed team locally.
        """
        import os
        from multiplayer.net_client import CLIENT_FALLBACK_PATH
        _old = getattr(self, "mp_client", None)
        _takeover = {
            "bundle": getattr(_old, "handoff_bundle", None),
            "secret": getattr(_old, "_join_secret", None),
            "lineage": getattr(_old, "lineage_id", "") or ""}
        _club = (getattr(_old, "team_id", None)
                 or getattr(_old, "_last_team_id", None))
        _ckpt = getattr(getattr(self, "mp_client", None), "_fallback_path",
                        None) or CLIENT_FALLBACK_PATH
        if not os.path.exists(_ckpt):
            raise FileNotFoundError(
                "No fallback checkpoint found (client_last_sync.hm).")
        if _takeover["secret"]:
            from multiplayer import snapshot
            with open(_ckpt, "rb") as _fh:
                snapshot.decode_snapshot(_fh.read(),
                                         secret=_takeover["secret"])
        _ok = False
        try:
            _ok = bool(self.save_manager.load_game(_ckpt))
        except Exception:
            _ok = False
        if not _ok:
            # Safe decode (PDSS/restricted legacy), then restore via
            # the real API (_restore_game_state; the old fallback
            # called a method that never existed and always failed).
            try:
                from save_load_system import read_save_file
                _data = read_save_file(_ckpt)
                _ok = bool(self.save_manager._restore_game_state(_data))
                if not _ok:
                    print("promote-to-host: checkpoint decode ok but "
                          "restore rejected the data")
            except Exception as _pe:
                print(f"promote-to-host fallback failed: {_pe}")
                _ok = False
        if not _ok:
            raise RuntimeError("Couldn't load the fallback checkpoint.")
        # Native: the UI layer owns host startup (it has the dialogs and
        # the event pump). Hand off via _ui_notify.
        # The checkpoint is the old host's save: its "user" club is theirs.
        _mine = self._mp_find_team(_club) if _club else None
        if _mine is not None:
            self.user_team = _mine
            for _t in self.league.teams:
                _t.is_user_team = _t is _mine
        self._ui_notify("mp_promote_to_host", _takeover)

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

    def _mp_request_save(self, params, team, manager):
        """A client asked the host to save: save canonically and broadcast
        a checkpoint notice so everyone knows the save landed."""
        import time as _time
        _now = _time.monotonic()
        if _now - getattr(self, "_mp_last_client_save", -1e9) < 60:
            return False, "The host saved less than a minute ago."
        self._mp_last_client_save = _now
        try:
            _label = f"Save requested by {manager}"
            self.save_manager.save_game()
            try:
                _host = getattr(self, "mp_host", None)
                if _host is not None:
                    _host.notify_checkpoint(
                        _label, str(getattr(self, "current_date", "")))
            except Exception:
                _log.debug("suppressed in _mp_request_save", exc_info=True)
            return True, "Game saved."
        except Exception as e:
            return False, f"Save failed: {e}"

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

    def _mp_seed_host_reservations(self, host):
        """Seed a new host's GM reservations from the league's save data.

        Teams whose saves carry an mp_gm_token are reserved for that GM:
        they auto-reclaim on rejoin and nobody else can squat them. Also
        stamps the host's own club with this machine's identity so the
        host's seat persists too.
        """
        try:
            _lg = getattr(self, "league", None)
            _res, _names = {}, {}
            for _t in (getattr(_lg, "teams", None) or []):
                _tok = getattr(_t, "mp_gm_token", "") or ""
                if _tok:
                    _res[_tok] = getattr(_t, "team_name", "")
                    _nm = getattr(_t, "mp_gm_name", "") or ""
                    if _nm:
                        _names[_tok] = _nm
            try:
                host.seed_reservations(_res, _names)
            except Exception:
                _log.debug("suppressed in _mp_seed_host_reservations", exc_info=True)
            # The host's own seat: stamp this machine's identity on the
            # local club so it persists like any other GM's.
            try:
                from multiplayer.net_client import get_machine_token as _gmt
                _mine = _gmt()
                _ut = getattr(self, "user_team", None)
                if _mine and _ut is not None:
                    _ut.mp_gm_token = _mine
                    _ut.is_human_managed = True
                    try:
                        _prof = getattr(self, "gm_profile", None) or {}
                        _nm = (_prof.get("name", "")
                               if isinstance(_prof, dict) else "")
                        if _nm:
                            _ut.mp_gm_name = str(_nm)
                    except Exception:
                        _log.debug("suppressed in _mp_seed_host_reservations", exc_info=True)
            except Exception:
                _log.debug("suppressed in _mp_seed_host_reservations", exc_info=True)
        except Exception:
            _log.debug("suppressed in _mp_seed_host_reservations", exc_info=True)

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

    def _mp_show_draft_clock(self, payload):
        """You're on the clock: pick a prospect (60s, then auto-pick).

        Eastside-standard UI: filterable/sortable available list with
        player cards, plus My Picks / All Picks tabs from the board.
        """
        clock_id = payload.get("clock_id", "")
        overall = payload.get("overall", 0)
        round_num = payload.get("round_num", 0)
        prospects = payload.get("prospects") or []
        board = payload.get("board") or []
        team_id = payload.get("team_id", "")
        if not prospects:
            return
        # Resolve prospect dicts -> snapshot Player objects so the
        # filter/card machinery works on real data.
        try:
            _by_id = {}
            _lg = getattr(self, "league", None)
            for _p in (getattr(_lg, "draft_prospects", None) or []):
                _by_id[str(getattr(_p, "id", ""))] = _p
        except Exception:
            _by_id = {}
        players = []
        for _pd in prospects:
            _p = _by_id.get(str(_pd.get("id", "")))
            if _p is not None:
                players.append(_p)
        if not players:
            return
        self._mp_draft_pick_window(
            title=f"Draft pick #{overall} -- you're on the clock",
            players=players, board=board, my_team_id=team_id,
            clock_id=clock_id, action_name="draft_pick",
            answer_attr="_mp_draft_answer",
            expire_toast="Draft clock expired -- auto-pick.",
            draft_button_text="DRAFT SELECTED PROSPECT",
            extra_columns=("rank", "pot"))

    def _mp_show_fantasy_clock(self, payload):
        """Fantasy draft: you're on the clock (60s, then auto-pick).

        Eastside-standard UI: filterable/sortable available list with
        player cards, plus My Picks / All Picks tabs from the board.
        The host sends the available player ids; this client resolves
        them against its snapshot for full Player objects.
        """
        clock_id = payload.get("clock_id", "")
        overall = payload.get("overall", 0)
        round_num = payload.get("round_num", 0)
        available_ids = payload.get("available_ids", []) or []
        shortlist = payload.get("shortlist", []) or []
        board = payload.get("board") or []
        team_id = payload.get("team_id", "")
        if not available_ids:
            return
        # Resolve ids -> snapshot Player objects (kept as objects so
        # filters, sorting, and player cards work on real data).
        try:
            _all = []
            _lg = getattr(self, "league", None)
            for _t in (getattr(_lg, "teams", None) or []):
                for _attr in ("roster", "ahl_roster", "prospects"):
                    _all.extend(getattr(_t, _attr, None) or [])
            _all.extend(getattr(_lg, "free_agents", None) or [])
            _by_id = {str(getattr(p, "id", "")): p for p in _all}
        except Exception:
            _by_id = {}
        players = [_by_id[str(_pid)] for _pid in available_ids
                   if str(_pid) in _by_id]
        if not players and shortlist:
            # Shortlist-only fallback: dicts can't drive filters/cards,
            # so there is nothing useful to show.
            return
        if not players:
            return
        self._mp_draft_pick_window(
            title=f"Fantasy pick #{overall} (Round {round_num}) -- "
                  f"your selection",
            players=players, board=board, my_team_id=team_id,
            clock_id=clock_id, action_name="fantasy_draft_pick",
            answer_attr="_mp_fantasy_answer",
            expire_toast="Fantasy clock expired -- auto-pick.",
            draft_button_text="DRAFT SELECTED PLAYER",
            extra_columns=())

    def _mp_show_promote_card(self, reason):
        """Non-modal disconnect card: offer host promotion without
        blocking. The last-synced state stays browsable either way."""
        # Native: route through _ui_notify; the UI layer shows the card.
        self._ui_notify("mp_disconnected", reason)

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
        asking = self._fa_asking_price(player, clause_kind=_clause_kind,
                                       team=team)
        effective = salary + bonus + _clause_val_mp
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

    def _mp_snapshot_failed(self, message):
        """A host snapshot that won't load is fatal for a client -- say so
        loudly instead of leaving a black/broken window."""
        self._ui_notify("error", "Could not join", message)
        self._ui_notify("mp_snapshot_failed", message)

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

    def _mp_team_context(self, team):
        """Host-side equivalent of the Morale window's team context."""
        ctx = {"win_pct": 0.5, "room_leadership": 50, "losing_streak": 0}
        try:
            import reputation_system as rs
            st = (getattr(getattr(self, "league", None), "standings", None)
                  or {}).get(getattr(team, "team_name", ""), {})
            w = st.get("W", st.get("Wins", 0))
            l = st.get("L", st.get("Losses", 0))
            otl = st.get("OTL", 0)
            ctx["win_pct"] = w / max(1, w + l + otl)
            ctx["losing_streak"] = int(st.get("losing_streak", st.get("streak", 0)) or 0)
            leaders = rs.team_hierarchy(list(getattr(team, "roster", []) or [])
                                        ).get("Team Leaders", [])
            if leaders:
                ctx["room_leadership"] = sum(
                    getattr(p, "leadership", 50) or 50 for p in leaders) / len(leaders)
        except Exception:
            _log.debug("suppressed in _mp_team_context", exc_info=True)
        return ctx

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
                speaker)
        except Exception as e:
            return False, f"Team talk failed: {e}"
        tier = (out or {}).get("tier", "steady") if isinstance(out, dict) \
            else "steady"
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

    def _mp_acting_as(self, team):
        """Context manager: run a block with the acting team as user_team
        (for machinery that addresses app.user_team), then restore.

        Was named _mp_swapped_user_team, which GameManager.__init__ also
        sets to None as an instance attribute; the attribute hid this
        method, so every caller raised TypeError on a real host."""
        import contextlib as _cl

        @ _cl.contextmanager
        def _ctx():
            _orig_ut = getattr(self, "user_team", None)
            _gm = getattr(self, "game_manager", None)
            _orig_gm_ut = getattr(_gm, "user_team", None) \
                if _gm is not None else None
            # The career (and its board) is the host's: another club's
            # deals must not be credited to it or held against it.
            _career = getattr(self, "career", None)
            _swap_career = _career is not None and team is not _orig_ut
            try:
                if _swap_career:
                    import manager_career
                    self.career = manager_career.CareerState()
                    self.career.prompts_enabled = False
                self.user_team = team
                if _gm is not None:
                    _gm.user_team = team
                yield
            finally:
                if _swap_career:
                    self.career = _career
                self.user_team = _orig_ut
                if _gm is not None:
                    _gm.user_team = _orig_gm_ut
        return _ctx()
