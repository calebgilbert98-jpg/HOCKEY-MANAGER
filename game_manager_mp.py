# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Multiplayer host/client handlers for GameManager (Item 10 extract).

Moved verbatim from game_manager.GameManager (92 ``_mp_*`` methods,
2026-12-29 delete-debt slice) so the domain module can shrink and the
MP surface can be audited on its own. ``GameManager`` inherits
``MultiplayerMixin``; method bodies, names and ``self`` contract are
unchanged. Split again by domain on 2027-01-01: trades, roster moves,
contracts, staff and drafts are in multiplayer/host_*.py; this module
keeps the session, the inbox claims and what they share. The one behavioural change: silent ``except: pass`` in the
moved code now logs at debug with traceback (fail-loud, not fail-hard:
MP probe paths must not crash a live session, but they may no longer
swallow errors invisibly). Guard: tests/test_item10_delete_debt.py
asserts zero except-pass in this module.

``_mp_is_claimed`` is ported from the legacy Tk HockeyManagerGUI
(archive/legacy_tk_2026-12-29/main.py) -- it was the only handler the
mp_adversarial chaos suite bound that GameManager lacked.
"""
import logging

from multiplayer.host_trades import TradeHandlers
from multiplayer.host_roster import (  # noqa: F401  (re-export)
    RosterHandlers, _player_needs_waivers)
from multiplayer.host_contracts import ContractHandlers
from multiplayer.host_staff import StaffHandlers
from multiplayer.host_drafts import DraftHandlers

_log = logging.getLogger("puck_dynasty.mp")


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


class MultiplayerMixin(TradeHandlers, RosterHandlers, ContractHandlers, StaffHandlers, DraftHandlers):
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

    def _mp_find_team(self, team_id):
            try:
                for t in self.league.teams:
                    if getattr(t, 'team_name', '') == team_id:
                        return t
            except Exception:
                _log.debug("suppressed in _mp_find_team", exc_info=True)
            return None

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

    def _mp_host_mode(self):
        return getattr(self, 'mp_host', None) is not None

    @staticmethod
    def _mp_is_goalie(player):
        # Item 10: the GameManager port had lost @staticmethod (legacy
        # GUI has it), so every MP set_lines/set_captaincy call raised
        # TypeError. Found by rebinding mp_adversarial to live handlers.
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(player)

    def _mp_peer_session_for_team(self, team_id):
        """session_id of the client managing team_id, or None."""
        try:
            peer = self.mp_host.find_peer_by_team(team_id)
            return getattr(peer, "session_id", None)
        except Exception:
            return None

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

    def _mp_show_promote_card(self, reason):
        """Non-modal disconnect card: offer host promotion without
        blocking. The last-synced state stays browsable either way."""
        # Native: route through _ui_notify; the UI layer shows the card.
        self._ui_notify("mp_disconnected", reason)

    def _mp_snapshot_failed(self, message):
        """A host snapshot that won't load is fatal for a client -- say so
        loudly instead of leaving a black/broken window."""
        self._ui_notify("error", "Could not join", message)
        self._ui_notify("mp_snapshot_failed", message)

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
