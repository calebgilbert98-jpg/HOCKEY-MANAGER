# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Captaincy assignment / mandatory-choice handlers for GameManager.

Moved verbatim from game_manager.GameManager (13 captaincy methods,
2026-12-31 delete-debt follow-up): game_manager.py had crept back to
18,707 lines, over the 18,500 Item 10 ratchet, as post-extract
features landed in the god module. Rather than loosen the ratchet,
the next cohesive cluster came out the same way the MP handlers did.
``GameManager`` inherits ``CaptaincyMixin``; method bodies, names and
the ``self`` contract are unchanged (the block's only module-level
dependency was the logger, kept on the same logger name).
Guard: tests/test_item10_delete_debt.py (size ratchet, zero
except-pass here, captaincy surface present on GameManager).
"""
import logging

_log = logging.getLogger("puck_dynasty.game_manager")


class CaptaincyMixin:
    def _assign_captaincy(self, team):
        """Assigns captain and alternate captains based on leadership attributes."""
        if not team.roster:
            return
            
        # Sort players by leadership
        leaders = sorted(team.roster, key=lambda p: p.leadership, reverse=True)
        
        # Assign captain (highest leadership)
        if leaders:
            leaders[0].captaincy = 'C'
            
        # Assign alternates (next two highest)
        if len(leaders) > 1:
            leaders[1].captaincy = 'A'
        if len(leaders) > 2:
            leaders[2].captaincy = 'A'
    
    def get_captaincy_deadline_info(self):
        """Days until opening night (first regular-season game) and deadline date.

        Used for the visible preseason captaincy timeline. Returns
        (days_remaining, deadline_date) or (None, None) if the schedule
        isn't available. Display-free, headless-safe.
        """
        try:
            from datetime import date as _date
            today = getattr(self, "current_date", None)
            if today is None:
                return None, None
            sched = getattr(getattr(self, "league", None), "schedule", None)
            if not sched:
                return None, None
            # Find the earliest non-preseason game on/after today.
            best = None
            for g in sched:
                try:
                    if isinstance(g, dict):
                        gd = g.get("date")
                        is_pre = bool(g.get("preseason"))
                    else:
                        # An old tuple row has no preseason flag; the
                        # season itself never starts before October.
                        gd = g[0] if len(g) > 0 else None
                        is_pre = getattr(gd, "month", 10) == 9
                    if is_pre or gd is None or gd < today:
                        continue
                    if best is None or gd < best:
                        best = gd
                except Exception:
                    continue
            if best is None:
                return None, None
            days = (best - today).days
            return max(0, days), best
        except Exception:
            return None, None

    def _ensure_captaincy(self, team) -> "str | None":
        """NHL Rule 6.1: every club must have exactly one captain -- and it
        can't be a goaltender. Idempotent: a valid existing captain is
        never overwritten, alternates are only topped up to two. Returns
        the new captain's name when one had to be named, else None."""
        try:
            from game_classes import PlayerPosition as _PP
        except Exception:
            _PP = None
        roster = list(getattr(team, "roster", None) or [])
        if not roster:
            return None

        def _is_goalie(p):
            from position_utils import is_goalie as _shared_is_goalie
            return _shared_is_goalie(p)

        def _lead(p):
            try:
                return int(getattr(p, "leadership", 50) or 50)
            except Exception:
                return 50

        def _tenure(p):
            try:
                from league_history import years_with_club
                return years_with_club(p)
            except Exception:
                return 0

        # Strip invalid letters first: goalie captains, duplicate Cs.
        changed = False
        for p in roster:
            if getattr(p, "captaincy", "") == "C" and _is_goalie(p):
                try:
                    p.captaincy = ""
                    changed = True
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        captains = [p for p in roster if getattr(p, "captaincy", "") == "C"]
        new_captain = None
        if len(captains) != 1:
            for p in captains:
                try:
                    p.captaincy = ""
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            skaters = [p for p in roster if not _is_goalie(p)]
            pool = skaters or roster

            def _ovr(p):
                try:
                    return int(p.overall_rating())
                except Exception:
                    return 0

            pick = max(pool, key=lambda p: (_lead(p), _tenure(p), _ovr(p)))
            try:
                pick.captaincy = "C"
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            new_captain = getattr(pick, "full_name", "A new captain")
            changed = True
        # Top up alternates to two among non-captain skaters.
        try:
            alternates = [p for p in roster
                          if getattr(p, "captaincy", "") == "A"]
            if len(alternates) < 2:
                cands = sorted(
                    (p for p in roster
                     if getattr(p, "captaincy", "") not in ("C", "A")
                     and not _is_goalie(p)),
                    key=lambda p: (_lead(p), _tenure(p)), reverse=True)
                for p in cands[:2 - len(alternates)]:
                    p.captaincy = "A"
                    changed = True
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if changed:
            # Item 7 follow-up: stamp letters dealt by auto-repair so the
            # human club can later be told apart from a human choice.
            try:
                team._captaincy_auto_assigned = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return new_captain

    # --- Item 7: mandatory captaincy user-choice blocker -------------------
    @staticmethod
    def _cap_letter_is_goalie(p) -> bool:
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    def _captaincy_needs_choice(self, team) -> bool:
        """True when the club does not already wear exactly 1 C + 2 As.

        Goalie-held letters count as invalid (NHL Rule 6.1). Display-free,
        so headless QA can exercise the firing logic without a display.
        """
        roster = list(getattr(team, "roster", None) or [])
        if not roster:
            return False
        caps = [p for p in roster if getattr(p, "captaincy", "") == "C"]
        alts = [p for p in roster if getattr(p, "captaincy", "") == "A"]
        if len(caps) != 1 or len(alts) != 2:
            return True
        if self._cap_letter_is_goalie(caps[0]):
            return True
        return any(self._cap_letter_is_goalie(p) for p in alts)

    def _captaincy_mandatory_window_open(self, team) -> bool:
        """True only while the mandatory captains picker may still fire
        for this club: before its first REGULAR-SEASON game of the
        season. R1(a): the dialog must never interrupt a season in
        progress -- past opening night, missing letters are repaired
        quietly via _ensure_captaincy instead.

        Signal: league.standings is rebuilt to 0-0-0 at season init and
        preseason exhibitions never touch it, so W+L+OTL > 0 means this
        club has started its regular season. Display-free, headless-QA
        safe. Fail-open (True) when the standings are unavailable so a
        weird state can never silently skip the pre-season prompt.
        """
        try:
            standings = getattr(getattr(self, "league", None),
                                "standings", None) or {}
            st = standings.get(getattr(team, "team_name", ""), None) or {}
            gp = (int(st.get("W", 0) or 0) + int(st.get("L", 0) or 0)
                  + int(st.get("OTL", 0) or 0))
            return gp == 0
        except Exception:
            return True

    def _validate_captaincy_pick(self, team, captain_name,
                                 alt1_name, alt2_name):
        """Validate a 1C+2A pick. Returns an error string when the pick is
        illegal, None when it is legal. Display-free, headless-QA safe."""
        by_name = {}
        for p in (getattr(team, "roster", None) or []):
            by_name.setdefault(getattr(p, "full_name", ""), p)
        c = (captain_name or "").strip()
        a1 = (alt1_name or "").strip()
        a2 = (alt2_name or "").strip()
        if not c or c not in by_name:
            return "Choose a captain (C) to continue."
        if not a1 or a1 not in by_name or not a2 or a2 not in by_name:
            return "Choose two alternate captains (A) to continue."
        if c == a1 or c == a2:
            return ("One player cannot wear both the C and an A \u2014 "
                    "pick a different alternate.")
        if a1 == a2:
            return "Pick two different alternate captains."
        if self._cap_letter_is_goalie(by_name[c]):
            return ("NHL Rule 6.1: a goaltender cannot be captain \u2014 "
                    "choose a skater for the C.")
        if (self._cap_letter_is_goalie(by_name[a1])
                or self._cap_letter_is_goalie(by_name[a2])):
            return ("NHL Rule 6.1: a goaltender cannot wear a letter \u2014 "
                    "choose skaters for the As.")
        # Voluntary-swap cooldown (captaincy_change.apply_letter_change
        # enforces it again on write; surface it here so the picker
        # shows the reason instead of a generic save failure).
        try:
            import captaincy_change as _cc
            err = _cc.letter_change_error(
                team, by_name[c], [by_name[a1], by_name[a2]],
                getattr(self, "current_date", None),
                season_started=self._captaincy_season_started(team))
            if err:
                return err
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return None

    def _captaincy_season_started(self, team) -> bool:
        """True once this club has played a regular-season game.

        Standings are rebuilt 0-0-0 at season init and preseason never
        touches them (same signal as the mandatory-window check);
        team.games_played is the fallback. Display-free.
        """
        try:
            if int(getattr(team, "games_played", 0) or 0) > 0:
                return True
            standings = getattr(getattr(self, "league", None),
                                "standings", None) or {}
            st = standings.get(getattr(team, "team_name", ""), None) or {}
            gp = (int(st.get("W", 0) or 0) + int(st.get("L", 0) or 0)
                  + int(st.get("OTL", 0) or 0))
            return gp > 0
        except Exception:
            return False

    def _persist_captaincy_pick(self, team, captain_name,
                                alt1_name, alt2_name, talked=False):
        """Write a validated 1C+2A pick onto the roster's captaincy field,
        the same by-name way the manual Set Captains tool does.

        Goes through captaincy_change.apply_letter_change: a voluntary
        mid-season swap is no longer free -- deposing a captain takes
        the deposition fallout, losing a letter loses its tenure, and
        the next voluntary change is cooldown-blocked (ValueError,
        letters untouched). Preseason picks stay free.
        """
        c = (captain_name or "").strip()
        a1 = (alt1_name or "").strip()
        a2 = (alt2_name or "").strip()
        by_name = {}
        for p in (getattr(team, "roster", None) or []):
            by_name.setdefault(getattr(p, "full_name", ""), p)
        import captaincy_change as _cc
        report = _cc.apply_letter_change(
            team, by_name.get(c),
            [by_name[n] for n in (a1, a2) if n in by_name],
            today=getattr(self, "current_date", None),
            league=getattr(self, "league", None),
            season_started=self._captaincy_season_started(team),
            talked=talked)
        for line in (report.get("news") or []):
            try:
                self.news_log.append(
                    {"date": getattr(self, "current_date", None),
                     "story": line})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # A human just chose these letters: never mistake them for
        # auto-repair later.
        try:
            team._captaincy_auto_assigned = False
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return report

    def _opening_night_captaincy_check(self, team, user_team):
        """One club's captaincy step. Returns the new captain's name when
        auto-repair named one (for the news story), else None.

        Phase-aware: during preseason the human club gets a non-blocking
        reminder (inbox task) instead of the modal picker -- captains are
        required before opening night, not before preseason. At the
        regular-season phase the mandatory picker blocks until the user
        chooses. AI clubs always take the silent auto-repair path.
        """
        if team is user_team and self._captaincy_needs_choice(team):
            phase = getattr(self, "_captaincy_check_phase", "regular")
            if phase == "preseason":
                # Non-blocking: remind the user to name captains before
                # opening night. The regular-season phase will enforce it.
                try:
                    self._captaincy_choice_pending = True
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return None
            self._require_captaincy_choice(team)
            return None
        from game_classes import is_human_managed
        if team is not user_team and is_human_managed(team) \
                and self._captaincy_needs_choice(team):
            # Another person's club in a multiplayer league: they pick in
            # preseason. The host cannot wait for them on opening night, so
            # anything still missing is filled in then, and they are told.
            early = getattr(self, "_captaincy_check_phase",
                            "regular") == "preseason"
            named = None if early else self._ensure_captaincy(team)
            self._mail_captaincy(team, early, named)
            return named
        return self._ensure_captaincy(team)

    def _mail_captaincy(self, team, early, named):
        from game_classes import EmailMessage
        send = getattr(self, "send_email_to_team", None) or getattr(
            getattr(self, "app", None), "send_email_to_team", None)
        if send is None:
            return
        text = ("Name a captain (C) and two alternates (A) before opening "
                "night. If the letters are still missing then, your coach "
                "hands them out.") if early else (
                f"The letters were not set for opening night, so your coach "
                f"named {named or 'a captain'} and two alternates. You can "
                "change them from the roster.")
        send(team, EmailMessage(
            sender="Assistant GM", sender_type="Staff",
            subject="Captains for the season", content=text,
            date_sent=getattr(self, "current_date", None)))

    def _require_captaincy_choice(self, team) -> bool:
        """Item 7: modal continuation blocker for the human club.

        Raises the non-dismissible captain picker and blocks until the
        user confirms exactly 1 C + 2 As. Returns True when a valid choice
        was made and persisted. When no display/popup manager is available
        (headless new-game setup), arms _captaincy_choice_pending instead
        so the GUI raises the blocker on startup -- never crashes.

        R1(a): the modal fires only before the club's first game of the
        season. Past that point the picker is never raised; missing
        letters are repaired quietly via _ensure_captaincy so the dialog
        can never interrupt a season in progress.
        """
        if not self._captaincy_needs_choice(team):
            self._captaincy_choice_pending = False
            return True
        if not self._captaincy_mandatory_window_open(team):
            try:
                self._ensure_captaincy(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            ok = not self._captaincy_needs_choice(team)
            self._captaincy_choice_pending = not ok
            return ok
        app = getattr(self, "app", None)
        mgr = getattr(app, "popup_manager", None) if app is not None else None
        if mgr is None:
            self._captaincy_choice_pending = True
            return False
        # R18: the Tk-only MandatoryCaptainsWindow lives in the legacy
        # windows module, which the native bundle must not import (tkinter
        # is hard-excluded). The legacy Tk app exposes
        # raise_mandatory_captains_window(); other hosts (native Qt,
        # headless) leave _captaincy_choice_pending armed and raise their
        # own blocker -- identical to the old ImportError fail-soft.
        raise_fn = getattr(app, "raise_mandatory_captains_window", None)
        if raise_fn is None:
            self._captaincy_choice_pending = True
            return False
        try:
            raise_fn(team)
        except Exception:
            self._captaincy_choice_pending = True
            return False
        ok = not self._captaincy_needs_choice(team)
        self._captaincy_choice_pending = not ok
        if ok:
            try:
                caps = [p for p in (getattr(team, "roster", None) or [])
                        if getattr(p, "captaincy", "") == "C"]
                if caps:
                    _story = (
                        f"\u00a9 {caps[0].full_name} has been named captain of "
                        f"the {getattr(team, 'team_name', 'club')}.")
                    _add = getattr(self, "add_news", None)
                    if callable(_add):
                        _add(_story)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return ok

    def _claim_user_team_captaincy(self, team) -> bool:
        """Reclaim the human club's letters from auto-repair.

        New-game setup auto-repairs every club before the user's team is
        known; without this, the user would silently inherit those letters
        and never be asked. When the club's letters came from auto-repair
        (stamped by _ensure_captaincy), strip them so the user picks during
        preseason. The picker is NOT armed here -- captaincy is required
        before opening night, not at setup. The phase check (first
        preseason + first regular-season game day) prompts the user.
        Returns True when letters were stripped.
        """
        if team is None:
            return False
        try:
            if getattr(team, "_captaincy_auto_assigned", False):
                for p in (getattr(team, "roster", None) or []):
                    try:
                        p.captaincy = ""
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                try:
                    team._captaincy_auto_assigned = False
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Do NOT arm _captaincy_choice_pending -- no blocker at
                # setup. The preseason phase check will prompt the user.
                return True
            # If the club has no valid letters, leave it letter-less; the
            # preseason phase check will prompt. Never auto-repair the
            # human club, never block at setup.
            if self._captaincy_needs_choice(team):
                return True
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return False

    def _captaincy_blocker_suppressed(self) -> bool:
        """Display-free: True while the mandatory-captains Continue blocker
        must stay suppressed. That is the fantasy draft itself (its own
        blocker covers it) and the post-fantasy-draft deferral window:
        rosters are letter-less by design until the first preseason game
        day arms the picker. Headless-QA safe."""
        if getattr(self, 'pending_fantasy_draft', False):
            return True
        return bool(getattr(self, '_fantasy_draft_captaincy_deferred', False))
