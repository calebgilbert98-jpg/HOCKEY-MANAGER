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
        """A joined player's fantasy pick: checked against their clock, the
        turn and the draft's cap and position rules, then made."""
        from multiplayer import fantasy_room
        return fantasy_room.take_pick(self, team, params)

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
            if _draft != "fantasy":     # over 1,000 picks: the board shows them
                self._mp_toast(
                    f"Draft pick #{_ov}: {_team} selects {_player}.")
            if _draft == "fantasy":
                from multiplayer import fantasy_room
                fantasy_room.on_update(self, payload)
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
        """You're on the clock in the fantasy draft: open the draft room,
        which holds the pool, the board and your queue."""
        from multiplayer import fantasy_room
        fantasy_room.on_clock(self, payload)
        self._mp_toast(f"You're on the clock: pick "
                       f"#{payload.get('overall', '?')}.")
        self._ui_notify("open_fantasy_draft")
