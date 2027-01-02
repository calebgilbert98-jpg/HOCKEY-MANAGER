# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Inbox one-shot / presser / team-talk handlers for GameManager.

Moved verbatim from game_manager.GameManager (17 methods, PD-30
2026-12-31 messy/redundant cleanup): the next cohesive cluster out of
the god module after game_manager_mp (Item 10) and
game_manager_captaincy (2026-12-31), rather than loosening the 18,500
line ratchet. ``GameManager`` inherits ``InboxMixin``; method bodies,
names and the ``self`` contract are unchanged. The block's only
module-level dependencies were the logger (kept on the same logger
name) and ``manager_career`` (same guarded import, same ``None``
fallback). Guard: tests/test_item10_delete_debt.py (size ratchet,
zero except-pass here, inbox surface present on GameManager).
"""
import logging

_log = logging.getLogger("puck_dynasty.game_manager")

try:
    import manager_career
except ImportError:
    manager_career = None


class InboxMixin:
    # -- Presser / team-talk / instruction (ported from Tk main.py;
    # native inbox called these on GameManager and silently failed) --
    # ------------------------------------------------------------------
    # Inbox one-shot guards (SP): the inbox screen hides buttons once a
    # decision is spent, but the engine entry points below are also
    # reached by the Assistant GM delegate, sim-to-date, stale/duplicate
    # message copies and double-clicks. Every guard therefore reads the
    # PERSISTED message state (action_done / action_data decided /
    # answered / talk_chosen -- all EmailMessage dataclass fields saved
    # via to_dict), never an in-memory set, so a save/reload cannot
    # re-arm a spent decision. Resolving also syncs the spent state to
    # duplicate copies of the same decision already sitting in the
    # inbox, so a copy cannot re-fire it; a legitimately re-issued
    # decision arriving later is a fresh message and stays live.
    # ------------------------------------------------------------------
    @staticmethod
    def _inbox_identity(message):
        """Identity of the underlying decision, for duplicate sync."""
        at = getattr(message, "action_type", None)
        data = getattr(message, "action_data", None) or {}
        if not isinstance(data, dict):
            data = {}
        cards = data.get("cards")
        if isinstance(cards, list) and cards:
            ident = ("cards", tuple(sorted(
                str(c.get("player_id")) for c in cards
                if isinstance(c, dict))))
        elif isinstance(data.get("offers"), list) and data.get("offers"):
            ident = ("offers", tuple(sorted(
                str(o.get("staff_id")) for o in data["offers"]
                if isinstance(o, dict))))
        elif data.get("negotiation_id") is not None:
            ident = ("negotiation", str(data.get("negotiation_id")))
        elif at == "media_fine_response":
            ident = ("fine", str(data.get("fine_name", "")),
                     str(data.get("fine_team", "")),
                     str(data.get("fine_date", ""))[:10])
        elif data.get("player_id") is not None:
            ident = ("player", str(data.get("player_id")),
                     str(data.get("asking_price", "")),
                     str(data.get("years", "")),
                     str(data.get("award_aav", "")),
                     str(data.get("aav", "")),
                     str(data.get("offering_team_name", "")))
        else:
            ident = ("mail", str(getattr(message, "subject", "") or ""),
                     str(data.get("game_date", "")))
        return (at, ident)

    def _inbox_copies(self, message):
        """Duplicate copies of this decision in the user inbox."""
        try:
            inbox = getattr(getattr(self, "user_team", None),
                            "inbox", None)
            msgs = list(getattr(inbox, "messages", None) or [])
        except Exception:
            return []
        key = self._inbox_identity(message)
        return [m for m in msgs
                if m is not message
                and self._inbox_identity(m) == key]

    def _sync_inbox_copies(self, message, mutate):
        """Apply ``mutate(copy)`` to duplicate copies (best-effort)."""
        for copy_msg in self._inbox_copies(message):
            try:
                mutate(copy_msg)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def retire_inbox_duplicates(self, message):
        """Mark duplicate copies of a resolved decision done."""
        def _retire(copy_msg):
            copy_msg.action_done = True
        self._sync_inbox_copies(message, _retire)

    def _claim_inbox_card(self, message, key, value, items_key,
                          id_key):
        """One-shot claim for a multi-card decision (RFA / buyout /
        staff). Returns the message data dict when this card is still
        live and has now been claimed (decided recorded + synced to
        duplicate copies BEFORE any effect runs, so a crash/reload
        mid-effect cannot re-arm it), or None when the card is already
        decided, the message is done, or the id is not one of the
        cards the message actually offered (the message is the
        authorization -- it cannot decide anyone it did not name)."""
        if getattr(message, "action_done", False):
            return None
        data = getattr(message, "action_data", None) or {}
        if not isinstance(data, dict):
            return None
        items = data.get(items_key) or []
        offered = {str(c.get(id_key)) for c in items
                   if isinstance(c, dict)}
        # A message authorizes only the ids it names; one with no card
        # list names nobody.
        if str(key) not in offered:
            return None
        decided = data.get("decided") or {}
        if not isinstance(decided, dict):
            decided = {}
        if str(key) in decided:
            return None
        decided[str(key)] = value
        data["decided"] = decided
        message.action_data = data
        if items and len(decided) >= len(items):
            message.action_done = True

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            cdecided = cdata.get("decided") or {}
            if not isinstance(cdecided, dict):
                cdecided = {}
            cdecided.setdefault(str(key), value)
            cdata["decided"] = cdecided
            copy_msg.action_data = cdata
            citems = cdata.get(items_key) or []
            if citems and len(cdecided) >= len(citems):
                copy_msg.action_done = True
        self._sync_inbox_copies(message, _sync)
        return data

    _PRESSER_CAP = 3

    def _presser_room_left(self, message, kind, wanted):
        """How much of ``wanted`` this presser may still move the board or
        the fans; what is used is kept on the message."""
        cap = self._PRESSER_CAP
        data = getattr(message, "action_data", None)
        if not isinstance(data, dict):
            return max(-cap, min(cap, wanted))
        used = data.setdefault("presser_used", {})
        before = used.get(kind, 0) or 0
        after = max(-cap, min(cap, before + wanted))
        used[kind] = after
        return after - before

    def _career_apply_press_answers(self, answers, kind,
                                    morale_used=None, message=None):
        """Apply presser answer effects; returns morale delta applied.

        ``morale_used`` is the signed morale already applied by this
        presser (answers arrive one question at a time): the whole
        presser is capped at +-3 total, not +-3 per question -- a
        six-question post-match presser paid +6 before this."""
        if not answers:
            return 0
        team = self.user_team
        total_morale = sum(a.get("morale_effect", 0) or 0 for a in answers)
        total_board = sum(a.get("board_effect", 0) or 0 for a in answers)
        total_fan = sum(a.get("fan_effect", 0) or 0 for a in answers)
        _delta = max(-3, min(3, total_morale))
        if morale_used is not None:
            _used = max(-3, min(3, morale_used))
            _delta = max(-3, min(3, _used + _delta)) - _used
        if team is not None:
            from reputation_system import press_lift
            _delta = press_lift(team, _delta)
        if _delta and team is not None:
            # Scale with the answers (+-1 each), capped: the old
            # flat +-5 per call paid +5 roster morale per question
            # when bundle answers applied one at a time.
            for pl in (getattr(team, "roster", []) or []):
                m = getattr(pl, "morale", 70)
                m = 70 if m is None else m
                pl.morale = max(1, min(100, m + _delta))
        # Board and fan reactions are capped over a whole presser the same
        # way, in the presser's own units.
        total_board = self._presser_room_left(message, "board", total_board)
        total_fan = self._presser_room_left(message, "fan", total_fan)
        if total_board:
            fn = getattr(getattr(getattr(self, "career", None), "board", None),
                         "apply_press_board_effect", None)
            if callable(fn):
                try:
                    fn(total_board, self.current_date.isoformat())
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        if total_fan and team is not None:
            try:
                from fan_sentiment import nudge_fan_sentiment
                nudge_fan_sentiment(team, total_fan * 2.5,
                                    reason=f"presser ({kind}): {total_fan:+d}",
                                    current_date=self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            hist = getattr(self.career, "press_history", None)
            if hist is None:
                self.career.press_history = hist = []
            hist.append({"date": self.current_date.isoformat(),
                         "type": kind,
                         "summary": f"{kind}: " + "; ".join(
                             a.get("label", "") for a in answers)})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return _delta if team is not None else 0

    def _presser_route_mp(self, ans, kind, message=None, q_index=None,
                          ans_index=None):
        """True if MP client mode routed the answer to the host. The
        message/question/answer ids let the host verify the answer
        against its canonical inbox copy and enforce one-shot."""
        try:
            if not self._mp_client_mode():
                return False
            from mp_routes import _mp_route as _route
            _a = {k: ans.get(k) for k in
                  ("label", "morale_effect", "board_effect", "fan_effect")
                  if isinstance(ans, dict)}
            _params = {"answers": [_a], "kind": kind}
            if message is not None:
                _params["message_id"] = str(getattr(message, "id", ""))
            if q_index is not None:
                _params["q_index"] = int(q_index)
            if ans_index is not None:
                _params["ans_index"] = int(ans_index)
            return bool(_route(self, "press_conference", _params))
        except Exception:
            return False

    def _answer_bundle_presser(self, message, q_index, ans_index):
        try:
            data = message.action_data or {}
            if not 0 <= q_index < len(data.get("presser") or []):
                return ""
            # One-shot: an answered (or skipped) question never applies
            # its morale/board/fan effects twice.
            answered = data.get("presser_answered") or []
            if data.get("presser_skipped") or (
                    0 <= q_index < len(answered) and answered[q_index]):
                reactions = data.get("presser_reactions") or {}
                return str(reactions.get(q_index,
                                         reactions.get(str(q_index), ""))
                           or "")
            ans = data["presser"][q_index]["answers"][ans_index]
            # Claim before applying: persisted answered state is the
            # guard, so it must land even if the effect path raises.
            while len(answered) <= q_index:
                answered.append(False)
            answered[q_index] = True
            data["presser_answered"] = answered
            message.action_data = data
            routed = self._presser_route_mp(ans, "pre-match", message,
                                        q_index, ans_index)
            if not routed:
                _used = data.get("presser_morale_applied", 0) or 0
                data["presser_morale_applied"] = _used + \
                    self._career_apply_press_answers(
                        [ans], "pre-match", morale_used=_used,
                        message=message)
            reaction = ans.get("reaction", "")
            data.setdefault("presser_reactions", {})[q_index] = reaction
            message.action_data = data
            self._sync_presser_copies(message, "presser_answered",
                                      "presser_reactions")
            return reaction or ("Answer sent -- host applies it."
                                if routed else "")
        except Exception as e:
            print(f"Bundle presser answer error (non-fatal): {e}")
            return ""

    def _sync_presser_copies(self, message, answered_key, reactions_key):
        """Sync answered/reaction state to duplicate presser copies."""
        data = getattr(message, "action_data", None) or {}

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            cans = list(cdata.get(answered_key) or [])
            for i, done in enumerate(data.get(answered_key) or []):
                while len(cans) <= i:
                    cans.append(False)
                if done:
                    cans[i] = True
            cdata[answered_key] = cans
            creact = cdata.get(reactions_key) or {}
            for k, v in (data.get(reactions_key) or {}).items():
                creact.setdefault(k, v)
            cdata[reactions_key] = creact
            if data.get("presser_skipped"):
                cdata["presser_skipped"] = True
            if data.get("presser_morale_applied") is not None:
                cdata["presser_morale_applied"] = \
                    data["presser_morale_applied"]
            copy_msg.action_data = cdata
        self._sync_inbox_copies(message, _sync)

    def _skip_bundle_presser(self, message):
        try:
            data = message.action_data or {}
            message.action_data = data
            if data.get("presser_skipped"):
                return
            questions = data.get("presser") or []
            answered = data.get("presser_answered") or []
            if questions and len(answered) >= len(questions) \
                    and all(answered):
                return  # already answered in full: nothing to skip
            data["presser_answered"] = [True] * len(questions)
            data["presser_skipped"] = True
            data.setdefault("presser_reactions", {})[-1] = (
                "No comment -- the GM had nothing for the press today.")
            message.action_data = data
            self._sync_presser_copies(message, "presser_answered",
                                      "presser_reactions")
        except Exception as e:
            print(f"Bundle presser skip error (non-fatal): {e}")

    @staticmethod
    def _auto_answer_index(question):
        """Professional default: best combined morale+board+fan, ties
        to the earliest (usually the measured answer)."""
        best_i, best_v = 0, None
        for i, a in enumerate(question.get("answers") or []):
            v = sum(a.get(k, 0) or 0 for k in
                    ("morale_effect", "board_effect", "fan_effect"))
            if best_v is None or v > best_v:
                best_i, best_v = i, v
        return best_i

    def _auto_bundle_presser(self, message):
        """1-click Auto: answer every unanswered pre-match question."""
        data = getattr(message, "action_data", None) or {}
        answered = data.get("presser_answered") or []
        n = 0
        for qi, q in enumerate(data.get("presser") or []):
            if qi < len(answered) and answered[qi]:
                continue
            self._answer_bundle_presser(message, qi,
                                        self._auto_answer_index(q))
            n += 1
        return n

    def _auto_postmatch_presser(self, message):
        data = getattr(message, "action_data", None) or {}
        answered = data.get("answered") or []
        n = 0
        for qi, q in enumerate(data.get("questions") or []):
            if qi < len(answered) and answered[qi]:
                continue
            self._answer_postmatch_presser(message, qi,
                                           self._auto_answer_index(q))
            n += 1
        return n

    def _answer_bundle_team_talk(self, message, opt_index):
        try:
            data = message.action_data or {}
            # One-shot: the talk (morale + sim boost) fires once; a
            # repeat returns the stored reaction, never re-applies.
            if data.get("talk_chosen") is not None:
                return str(data.get("talk_reaction", "") or "")
            opt = data["talk_options"][opt_index]
            try:
                if self._mp_client_mode():
                    from mp_routes import _mp_route as _route
                    _o = {k: opt.get(k) for k in
                          ("label", "text", "boost", "morale", "fit")
                          if isinstance(opt, dict)}
                    # Message + option index let the host claim the
                    # bundle talk one-shot against its canonical copy
                    # (option alone is the manager-hub verb shape).
                    if _route(self, "team_talk", {
                            "option": _o,
                            "message_id": str(
                                getattr(message, "id", "")),
                            "opt_index": int(opt_index)}):
                        data["talk_chosen"] = opt_index
                        data["talk_boost"] = 1.0
                        data["talk_reaction"] = "Talk sent -- host applies it."
                        message.action_data = data
                        self._sync_bundle_choice_copies(message)
                        return data["talk_reaction"]
                    return "Not sent: the host could not be reached."
            except Exception as e:
                _log.debug("suppressed exception", exc_info=True)
                return f"Not sent: {e}"
            # Claim before applying (persisted guard state first).
            data["talk_chosen"] = opt_index
            message.action_data = data
            reaction, boost = manager_career.apply_team_talk(
                self.user_team, opt, {
                    **(data.get("talk_context") or {}),
                    "today": self.current_date.isoformat(),
                    "seed": getattr(self, "rng_seed", None)})
            data["talk_boost"] = float(boost)
            data["talk_reaction"] = reaction
            message.action_data = data
            self._sync_bundle_choice_copies(message)
            return reaction
        except Exception as e:
            print(f"Bundle team talk error (non-fatal): {e}")
            return ""

    def _sync_bundle_choice_copies(self, message):
        """Sync talk/instruction choices to duplicate bundle copies."""
        data = getattr(message, "action_data", None) or {}

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            for k in ("talk_chosen", "talk_boost", "talk_reaction",
                      "instruction_chosen"):
                if data.get(k) is not None and cdata.get(k) is None:
                    cdata[k] = data[k]
            copy_msg.action_data = cdata
        self._sync_inbox_copies(message, _sync)

    def _answer_bundle_instruction(self, message, opt_id):
        try:
            data = message.action_data or {}
            # One-shot: the bench's instruction is set once, not
            # swapped after the fact through a stale copy.
            if data.get("instruction_chosen") is not None:
                return
            valid = {o.get("id") for o in (data.get("instruction_options")
                                           or [])}
            if opt_id in valid:
                data["instruction_chosen"] = opt_id
                message.action_data = data
                self._sync_bundle_choice_copies(message)
        except Exception as e:
            print(f"Bundle instruction error (non-fatal): {e}")

    def _answer_postmatch_presser(self, message, q_index, ans_index):
        try:
            data = message.action_data or {}
            if not 0 <= q_index < len(data.get("questions") or []):
                return ""
            # One-shot per question (persisted answered/action_done).
            answered = data.get("answered") or []
            if getattr(message, "action_done", False) or (
                    0 <= q_index < len(answered) and answered[q_index]):
                reactions = data.get("reactions") or {}
                return str(reactions.get(q_index,
                                         reactions.get(str(q_index), ""))
                           or "")
            ans = data["questions"][q_index]["answers"][ans_index]
            kind = str(data.get("kind", "post-match"))
            # Claim before applying.
            while len(answered) <= q_index:
                answered.append(False)
            answered[q_index] = True
            data["answered"] = answered
            if len(answered) >= len(data.get("questions") or []) \
                    and all(answered):
                message.action_done = True
            message.action_data = data
            routed = self._presser_route_mp(ans, kind, message,
                                        q_index, ans_index)
            if not routed:
                _used = data.get("presser_morale_applied", 0) or 0
                data["presser_morale_applied"] = _used + \
                    self._career_apply_press_answers(
                        [ans], kind, morale_used=_used,
                        message=message)
            reaction = ans.get("reaction", "")
            data.setdefault("reactions", {})[q_index] = reaction
            message.action_data = data
            self._sync_presser_copies(message, "answered", "reactions")
            if getattr(message, "action_done", False):
                self.retire_inbox_duplicates(message)
            return reaction or ("Answer sent -- host applies it."
                                if routed else "")
        except Exception as e:
            print(f"Post-match presser answer error (non-fatal): {e}")
            return ""
