# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host side of multiplayer. The entry and fantasy drafts: picks, clocks and pick windows.

A mixin of game_manager_mp.MultiplayerMixin: self is the GameManager.
"""
import logging

_log = logging.getLogger("puck_dynasty.mp")


class DraftHandlers:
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
