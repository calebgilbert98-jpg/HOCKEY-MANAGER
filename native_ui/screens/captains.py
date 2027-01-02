"""Captains: current C/A display, picker dropdowns, candidate list.

Calls the game object directly -- no Flask/HTTP. Validation uses the
real game validators when available
(GameManager._validate_captaincy_pick / _persist_captaincy_pick, the
same by-name flow the manual Set Captains tool uses), with a
client-side fallback (same player cannot hold two letters) and a
manual captaincy-flag fallback when the game methods are missing.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QFrame, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox,
)
from PySide6.QtCore import Qt

from manager_career import get_player_personality

from .base import (BaseScreen, SortItem, make_table, player_pos,
                   decorate_player_row, pot_text, morale_text, health_text,
                   avatar_icon, pos_pill, pill_label, ovr_pill, tier_label)
from .fog_display import leadership_word
from native_ui.dialogs import modal
from native_ui.theme import style_text


class CaptainsScreen(BaseScreen):
    title = "Captains"

    def _build_body(self):
        # Current C/A display block
        self._current_slots = {}
        cur_row = QHBoxLayout()
        cur_row.setSpacing(16)
        for slot_id, letter in (("c", "C"), ("a1", "A"), ("a2", "A")):
            frame = QFrame()
            frame.setObjectName("tile")
            layout = QVBoxLayout(frame)
            layout.setContentsMargins(18, 12, 18, 12)
            letter_lbl = QLabel(letter)
            style_text(letter_lbl, "accent", 36, 800)
            letter_lbl.setAlignment(Qt.AlignCenter)
            face_lbl = QLabel()
            face_lbl.setAlignment(Qt.AlignCenter)
            name_lbl = QLabel("Vacant")
            style_text(name_lbl, "text_strong", 15, 700)
            name_lbl.setAlignment(Qt.AlignCenter)
            name_lbl.setWordWrap(True)
            meta_lbl = QLabel("pick below")
            style_text(meta_lbl, "muted", 12)
            meta_lbl.setAlignment(Qt.AlignCenter)
            meta_lbl.setWordWrap(True)
            layout.addWidget(letter_lbl)
            layout.addWidget(face_lbl)
            layout.addWidget(name_lbl)
            layout.addWidget(meta_lbl)
            cur_row.addWidget(frame, 1)
            self._current_slots[slot_id] = (name_lbl, face_lbl, meta_lbl)
        self._layout.addLayout(cur_row)

        # Picker
        pick_head = QLabel("Choose new captaincy")
        pick_head.setObjectName("section-header")
        self._layout.addWidget(pick_head)
        picker = QHBoxLayout()
        picker.setSpacing(16)
        self._combos = {}
        for slot_id, label in (("c", "Captain (C)"),
                               ("a1", "Alternate (A)"),
                               ("a2", "Alternate (A)")):
            wrap = QWidget()
            wrap_layout = QVBoxLayout(wrap)
            wrap_layout.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(label)
            style_text(lab, "muted", 13)
            combo = QComboBox()
            combo.setMinimumWidth(150)
            wrap_layout.addWidget(lab)
            wrap_layout.addWidget(combo)
            picker.addWidget(wrap)
            self._combos[slot_id] = combo
        picker.addStretch()
        self._layout.addLayout(picker)

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Set captains")
        save_btn.setObjectName("primary-btn")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)
        self._status = QLabel("")
        style_text(self._status, "warn", 13)
        self._status.setWordWrap(True)
        btn_row.addWidget(self._status, 1)
        self._layout.addLayout(btn_row)

        # Candidates (by leadership word, then name)
        cand_head = QLabel("Candidates")
        cand_head.setObjectName("section-header")
        self._layout.addWidget(cand_head)
        note = QLabel("Grouped by leadership, then by name. Click "
                      "a candidate to fill the first vacant letter. "
                      "Goaltenders (NHL Rule 6.1) and injured players "
                      "are excluded.")
        note.setWordWrap(True)
        style_text(note, "muted", 13)
        self._layout.addWidget(note)

        self._cand_table = make_table(
            ["PLAYER", "POS", "AGE", "OVR", "POT", "LEADERSHIP",
             "TEAMWORK", "PERSONALITY", "NHL GAMES", "MORALE"],
            [248, 56, 48, 64, 96, 112, 104, 120, 100, 96])
        self._cand_table.setMinimumHeight(200)
        self._cand_table.cellClicked.connect(self._on_candidate_click)
        self._layout.addWidget(self._cand_table, 1)

    # --- game access -------------------------------------------------------
    def _team(self):
        for src in (self.game,
                    getattr(self.game, "game_manager", None)
                    if self.game is not None else None):
            if src is None:
                continue
            try:
                team = getattr(src, "user_team", None)
            except Exception:
                team = None
            if team is not None:
                return team
        return None

    def _roster(self):
        team = self._team()
        try:
            return list(getattr(team, "roster", None) or [])
        except Exception:
            return []

    @staticmethod
    def _leadership(p):
        try:
            return int(getattr(p, "leadership", 0) or 0)
        except Exception:
            return 0

    def _candidate_key(self, p):
        """By the leadership word on the screen, then by name: a finer
        order would give the hidden number away."""
        v = self._leadership(p)
        return (-sum(v >= cut for cut in (50, 65, 75, 85)),
                getattr(p, "full_name", "") or "")

    @staticmethod
    def _overall(p):
        try:
            return int(getattr(p, "overall_rating")())
        except Exception:
            try:
                return int(getattr(p, "overall", 50))
            except Exception:
                return 50

    @staticmethod
    def _personality(p):
        try:
            return get_player_personality(p)
        except TypeError:       # an id from outside the game's own numbering
            return "—"

    @staticmethod
    def _is_goalie(p):
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    @staticmethod
    def _pos_str(p):
        return player_pos(p)

    # --- refresh -----------------------------------------------------------
    def refresh(self):
        roster = self._roster()

        # Current letters
        cur = {"c": None, "a1": None, "a2": None}
        alts = []
        for p in roster:
            letter = (getattr(p, "captaincy", "") or "").strip()
            if letter == "C" and cur["c"] is None:
                cur["c"] = p
            elif letter == "A":
                alts.append(p)
        if alts:
            cur["a1"] = alts[0]
        if len(alts) > 1:
            cur["a2"] = alts[1]
        for slot_id, (name_lbl, face_lbl, meta_lbl) in \
                self._current_slots.items():
            p = cur[slot_id]
            if p is None:
                name_lbl.setText("Vacant")
                face_lbl.clear()
                meta_lbl.setText("pick below — not pre-filled")
            else:
                name_lbl.setText(getattr(p, "full_name", "—"))
                face_lbl.setPixmap(avatar_icon(p, size=40).pixmap(40, 40))
                hlabel, ok = health_text(p)
                meta_lbl.setText(
                    f"{player_pos(p)} · Age {getattr(p, 'age', '?')} · "
                    f"{self._overall(p)} OVR {tier_label(self._overall(p), p)} · "
                    f"Leadership {leadership_word(self._leadership(p))}"
                    + ("" if ok else f" · ⚠ {hlabel}"))

        # Dropdowns (leadership-sorted, current holders preselected).
        # Beta22 footage: the prefilled Alternate was the goalie and
        # "Set captains" rejected its own default (Rule 6.1). Goalies
        # are not letter-eligible, so they are not picker candidates
        # at all; defaults are three DISTINCT eligible skaters even
        # when some slots already have (valid or invalid) holders.
        # Injured players are not candidates: a letter on IR helps
        # nobody and the old picker happily pre-filled one.
        ordered = sorted(
            (p for p in roster if not self._is_goalie(p)
             and health_text(p)[1]),
            key=self._candidate_key)
        used = set()
        for slot_id, combo in self._combos.items():
            combo.blockSignals(True)
            combo.clear()
            # Cards and picker must agree: a vacant letter stays
            # vacant in the picker (the old build pre-filled the
            # top candidate, so it looked set while cards said —).
            combo.addItem("— vacant —", None)
            for p in ordered:
                label = getattr(p, "full_name", "?") or "?"
                letter = (getattr(p, "captaincy", "") or "").strip()
                if letter in ("C", "A"):
                    label = f"{label} ({letter})"
                label += (f" · {player_pos(p)} · {self._overall(p)} OVR"
                          f" · LDR {leadership_word(self._leadership(p))}")
                combo.addItem(label, p)
            holder = cur[slot_id]
            if (holder is not None and holder in ordered
                    and id(holder) not in used):
                used.add(id(holder))
                combo.setCurrentIndex(ordered.index(holder) + 1)
            else:
                combo.setCurrentIndex(0)
            combo.blockSignals(False)

        # Candidate table
        team = self._team()
        self._cand_table.setSortingEnabled(False)
        self._cand_table.setRowCount(len(ordered))
        for row, p in enumerate(ordered):
            vals = [
                getattr(p, "full_name", "?") or "?",
                self._pos_str(p),
                str(getattr(p, "age", "?")),
                str(self._overall(p)),
                pot_text(p, team=team)[0],
                leadership_word(self._leadership(p)),
                leadership_word(getattr(p, "teamwork", None)),
                self._personality(p),
                str(int(getattr(p, "nhl_games_played", 0) or 0)),
                morale_text(p)[0],
            ]
            for col, val in enumerate(vals):
                item = SortItem(val)
                if col in (5, 6):
                    # Band rank only -- exact ratings stay fogged.
                    item._sort_key = ("—", "Quiet", "Average", "Solid",
                                      "Strong", "Elite").index(val)
                    item.setData(Qt.UserRole, item._sort_key)
                    item.setToolTip(
                        ("Leadership" if col == 5 else "Teamwork")
                        + " band (Elite 85+ · Strong 75+ · "
                        "Solid 65+ · Average 50+ · Quiet below) — "
                        "exact rating is not shown.")
                elif col >= 2:
                    try:
                        item._sort_key = int(val); item.setData(Qt.UserRole, item._sort_key)
                    except (ValueError, TypeError):
                        pass
                self._cand_table.setItem(row, col, item)
            self._cand_table.item(row, 0).setData(Qt.UserRole + 1, p)
            decorate_player_row(self._cand_table, row, p, 0, 1, 3)
        self._cand_table.setSortingEnabled(True)
        self._cand_table.sortByColumn(5, Qt.DescendingOrder)

    def _on_candidate_click(self, row, _col):
        item = self._cand_table.item(row, 0)
        p = item.data(Qt.UserRole + 1) if item else None
        if p is None:
            return
        chosen = {id(c.currentData()) for c in self._combos.values()
                  if c.currentData() is not None}
        if id(p) in chosen:
            return
        for combo in self._combos.values():
            if combo.currentData() is None:
                idx = combo.findData(p)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                    self._status.setText(
                        f"{getattr(p, 'full_name', '?')} slotted — "
                        "press Set captains to confirm.")
                return
        self._status.setText("All letters filled — clear one in the "
                             "pickers first.")

    # --- save ---------------------------------------------------------------
    def _validate_pick(self, cap, a1, a2):
        """Client-side validation: same player cannot hold two letters."""
        names = {
            "captain": getattr(cap, "full_name", "") or "",
            "alt1": getattr(a1, "full_name", "") or "",
            "alt2": getattr(a2, "full_name", "") or "",
        }
        if not cap or not a1 or not a2:
            return "Select a player for the C and both As."
        for p in (cap, a1, a2):
            if not health_text(p)[1]:
                return (f"{getattr(p, 'full_name', '?')} is injured — "
                        "pick a healthy letter-wearer.")
        if cap is a1 or cap is a2:
            return ("One player cannot wear both the C and an A — "
                    "pick a different alternate.")
        if a1 is a2:
            return "Pick two different alternate captains."
        # Full game validation (goalie letter rules, etc.) when available.
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            validate = getattr(gm, "_validate_captaincy_pick", None)
            if validate is not None and self._team() is not None:
                err = validate(self._team(), names["captain"],
                               names["alt1"], names["alt2"])
                if err:
                    return str(err)
        except Exception:
            pass
        return None

    def _speak_first(self, new_captain, team):
        """Taking the C off an established captain: does he hear it from
        you first? True/False, or None when the change is called off."""
        import captaincy_change as cc
        old, _alts = cc.current_letters(team)
        if old is None or old is new_captain \
                or not cc.is_established_captain(old):
            return False
        name = getattr(old, "full_name", "your captain")
        answer = modal.question(
            self, "Taking the C",
            f"Speak with {name} before the room finds out? A talk first "
            "makes him likelier to accept it. No: he hears it with "
            "everyone else.",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            QMessageBox.Yes)
        if answer == QMessageBox.Cancel:
            return None
        return answer == QMessageBox.Yes

    def _save(self):
        cap = self._combos["c"].currentData()
        a1 = self._combos["a1"].currentData()
        a2 = self._combos["a2"].currentData()

        err = self._validate_pick(cap, a1, a2)
        if err:
            self._status.setText(err)
            return

        team = self._team()
        if team is None:
            self._status.setText("No team loaded.")
            return

        names = [getattr(p, "full_name", "") or ""
                 for p in (cap, a1, a2)]
        talked = self._speak_first(cap, team)
        if talked is None:
            return
        # Multiplayer client: the host owns the letters. Send the pick
        # and leave the local copy alone (a local write vanished on the
        # next sync, and the host's cooldown and fallout never ran).
        try:
            routed = self._mp_route("set_captaincy", {
                "captain_id": str(getattr(cap, "id", "")),
                "alt_ids": [str(getattr(a1, "id", "")),
                            str(getattr(a2, "id", ""))],
                "deposition": {"talked": talked}})
        except Exception as e:
            self._status.setText(
                f"Couldn't reach the host ({e}). Nothing changed.")
            return
        if routed:
            try:
                gm = getattr(self.game, "game_manager", None)
                if gm is not None:
                    gm._captaincy_choice_pending = False
            except Exception:
                pass
            self._status.setText(
                f"Sent to the host: C — {names[0]}, A — {names[1]}, "
                f"A — {names[2]}. It shows here after the next sync.")
            return
        persisted = False
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            persist = getattr(gm, "_persist_captaincy_pick", None)
            if persist is not None:
                persist(team, *names, talked=talked)
                persisted = True
        except Exception as e:
            self._status.setText(f"Save failed: {e}")
            return

        if not persisted:
            # Manual fallback: mirror the bridge set_captains op.
            try:
                roster = self._roster()
                for p in roster:
                    if (getattr(p, "captaincy", "") or "") in ("C", "A"):
                        p.captaincy = ""
                by_name = {getattr(p, "full_name", ""): p for p in roster}
                if names[0] in by_name:
                    by_name[names[0]].captaincy = "C"
                for n in names[1:]:
                    q = by_name.get(n)
                    if q is not None and q is not by_name.get(names[0]):
                        q.captaincy = "A"
                try:
                    team._captaincy_auto_assigned = False
                except Exception:
                    pass
            except Exception as e:
                self._status.setText(f"Save failed: {e}")
                return

        # Same as the bridge op: clear the pending-captaincy blocker flag.
        try:
            gm = getattr(self.game, "game_manager", None)
            if gm is not None:
                gm._captaincy_choice_pending = False
        except Exception:
            pass

        self._status.setText(
            f"Captaincy set: C — {names[0]}, A — {names[1]}, "
            f"A — {names[2]}")
        # Refresh BEFORE the success modal: footage showed the C/A
        # cards still "—" behind it because refresh ran after.
        self.refresh()
        modal.information(
            self, "Captains",
            f"Captaincy set:\nC — {names[0]}\nA — {names[1]}\nA — {names[2]}")
