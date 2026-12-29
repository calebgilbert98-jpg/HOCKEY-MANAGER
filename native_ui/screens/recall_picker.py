"""Recall Picker screen: when the NHL club can't dress 18+2 and the farm
has recallable players, show them best-first with one-click Recall.

Native port of HockeyManagerGUI.open_recall_picker (main branch, main.py).
Calls the game object DIRECTLY -- no Flask/HTTP, no command queue.

Game methods used (all real, same as the Tkinter version):
  - roster_limits.lineup_shortfall(team)        (skaters, goalies needed)
  - roster_limits.recall_candidates(team, ...)  (best-first candidates)
  - roster_limits._overall(p)                   (display OVR)
  - roster_limits._player_nhl_salary(p)         (recall cap hit)
  - roster_limits._recall_fits_cap(team, p)     (cap note per row)
  - roster_limits.ensure_dressed_lineup_auto(team)  (emergency fillers)
  - game.call_up_to_nhl(player)                 (one-click recall;
      returns (success, message) on GameManager)

Non-modal in spirit: refresh() re-reads the shortfall every time the
screen is shown, and the screen auto-shows the healthy state once the
lineup is covered. Never raises.
"""

from PySide6.QtWidgets import (
    QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout
from native_ui.theme import TOKENS, style_text
from native_ui.safe import safe_call


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="recall_picker/resolve_gm") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="recall_picker/resolve_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="recall_picker/resolve_user_team"))


_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G",
    "C": "C", "LW": "LW", "RW": "RW", "LD": "LD", "RD": "RD", "G": "G",
}


def _pos_str(p):
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context="recall_picker/player_position")
    raw = getattr(pos, "value", pos)
    try:
        s = str(raw or "")
        if "." in s:
            s = s.split(".")[-1]
        return _POSITION_ABBR.get(s.strip().upper(),
                                  s.strip().upper() or "?")
    except Exception:
        return "?"


def _player_name(p):
    first = safe_call(lambda: getattr(p, "first_name", ""), "", context="recall_picker/player_first_name") or ""
    last = safe_call(lambda: getattr(p, "last_name", ""), "", context="recall_picker/player_last_name") or ""
    full = safe_call(lambda: getattr(p, "full_name", ""), "", context="recall_picker/player_full_name") or ""
    name = full or (first + " " + last).strip()
    return name or "?"


def _fmt_salary(sal):
    try:
        return f"${int(sal or 0) / 1e6:.2f}M"
    except Exception:
        return "--"


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class RecallPickerScreen(BaseScreen):
    """Tier-2 recall picker: cover a dressed-lineup shortfall from the farm."""

    title = "Recall Picker"

    def _build_body(self):
        # --- shortfall banner ---
        self._banner = QLabel("")
        self._banner.setWordWrap(True)
        self._banner.setObjectName("section-header")
        self._layout.addWidget(self._banner)

        self._sub = QLabel(
            "Recall from your farm team -- same as real NHL clubs do. "
            "Emergency fill-ins stay the last resort.")
        self._sub.setWordWrap(True)
        self._layout.addWidget(self._sub)

        # --- candidate list ---
        self._cand_group = QGroupBox("Farm recalls (best first)")
        cand_layout = QVBoxLayout(self._cand_group)
        self._cand_count = QLabel("")
        cand_layout.addWidget(self._cand_count)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._body = QWidget()
        self._rows = QVBoxLayout(self._body)
        self._rows.setSpacing(6)
        self._rows.addStretch()
        self._scroll.setWidget(self._body)
        cand_layout.addWidget(self._scroll)
        self._layout.addWidget(self._cand_group, 1)
        self._context_host = QWidget()
        self._context_lay = QVBoxLayout(self._context_host)
        self._context_lay.setContentsMargins(0, 0, 0, 0)
        self._context_lay.setSpacing(8)
        self._layout.addWidget(self._context_host, 1)

        # --- bottom bar: filler escape hatch ---
        bottom = QHBoxLayout()
        self._filler_btn = QPushButton("Summon emergency fillers instead")
        self._filler_btn.clicked.connect(self._summon_fillers)
        bottom.addWidget(self._filler_btn)
        bottom.addStretch()
        self._close_btn = QPushButton("Close")
        self._close_btn.clicked.connect(
            lambda: self.navigate_to("hub"))
        bottom.addWidget(self._close_btn)
        self._layout.addLayout(bottom)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._layout.addWidget(self._status)

        self.refresh()

    # -- rows ---------------------------------------------------------

    def _clear_rows(self):
        clear_layout(self._rows)
        self._rows.addStretch()

    def _make_row(self):
        row = QFrame()
        row.setObjectName("tile")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 6, 10, 6)
        return row, lay

    # -- refresh -------------------------------------------------------

    def _dense_panel(self, title, rows, accent):
        frame = QFrame(); frame.setObjectName("panel")
        frame.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 10); lay.setSpacing(2)
        head = QLabel(str(title).upper()); head.setObjectName("panel-title")
        lay.addWidget(head)
        for row in rows or [("—", "")]:
            left, right = (list(row) + [""])[:2] if isinstance(
                row, (tuple, list)) else (row, "")
            h = QHBoxLayout(); h.setSpacing(8)
            ll = QLabel(str(left)); style_text(ll, "text_soft", 14)
            ll.setWordWrap(True); ll.setMinimumHeight(28)
            h.addWidget(ll, 1)
            if str(right) != "":
                rl = QLabel(str(right))
                style_text(rl, "text_strong", 14, 700)
                rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                h.addWidget(rl)
            lay.addLayout(h)
        lay.addStretch()
        return frame

    def _render_context(self, healthy):
        from PySide6.QtWidgets import QGridLayout
        from .base import (club_snapshot_rows, soul_hero, team_accent,
                           top_player_rows, user_team as _ut)
        clear_layout(self._context_lay)
        accent = team_accent(self.game)
        team = _ut(self.game)
        ahl = list(getattr(team, "ahl_roster", []) or []) if team else []
        prosp = list(getattr(team, "prospects", []) or []) if team else []
        roster = list(getattr(team, "roster", []) or []) if team else []
        if healthy:
            # Full depth board fills the screen (was: empty candidate
            # box over three short panels at the bottom).
            try:
                import roster_limits as _rl
                sk = _rl.dressable_skaters(team) if team else 0
                go = _rl.dressable_goalies(team) if team else 0
            except Exception:
                sk = go = 0
            self._context_lay.addWidget(soul_hero(
                "Lineup healthy — depth board",
                "The club can dress a full 18+2. No recalls needed; "
                "this is who is next if injuries hit.",
                [("Dressable skaters", f"{sk} / 18"),
                 ("Dressable goalies", f"{go} / 2"),
                 ("On the farm", f"{len(ahl)} players"),
                 ("Prospects", f"{len(prosp)} players")], accent))
            # Next man up per position from the farm (real best-first).
            try:
                import roster_limits as _rl
                cands = _rl.recall_candidates(team, 18, 2) or []
            except Exception:
                cands = []
            counts, next_rows = {}, []
            for p in cands:
                pos = _pos_str(p)
                counts[pos] = counts.get(pos, 0) + 1
                if counts[pos] > 2:
                    continue
                tag = pos if counts[pos] == 1 else f"2nd {pos}"
                next_rows.append(
                    (f"{tag}: {_player_name(p)}",
                     str(_rl._overall(p))))
            hurt = [(f"{_player_name(p)} ({_pos_str(p)})", "unavailable")
                    for p in roster
                    if getattr(p, "is_injured", False)]
            snap, _ = club_snapshot_rows(self.game)
            panels = [
                ("Farm depth — first recalls",
                 top_player_rows(self.game, 12, pool="ahl_roster")),
                ("Prospects behind them",
                 top_player_rows(self.game, 12, pool="prospects")),
                ("Next man up by position",
                 (next_rows + hurt)[:12] or [("Farm is empty", "")]),
                ("NHL roster they would join",
                 top_player_rows(self.game, 12)),
                ("Club snapshot", (snap + [
                    ("NHL roster", f"{len(roster)} players"),
                    ("AHL roster", f"{len(ahl)} players"),
                    ("Prospects", f"{len(prosp)} players"),
                    ("Dressable", f"{sk} skaters · {go} goalies"),
                    ("Recall rule", "best-first, cap-checked"),
                    ("Emergency fillers", "last resort only"),
                ])[:12]),
                ("How recalls work", [
                    ("Shortfall", "screen flags it here"),
                    ("Candidates", "farm, best first"),
                    ("Cap check", "per candidate row"),
                    ("Two-way deals", "cheaper recalls"),
                    ("One click", "Recall button per row"),
                    ("Fillers", "league-minimum, auto-released"),
                    ("Healthy again", "fillers released"),
                    ("AHL page", "full farm roster"),
                    ("Lines", "slot the recall in"),
                    ("Waivers", "check exposure first"),
                    ("IR", "frees a roster spot"),
                    ("Prospects", "ELC before recall"),
                ]),
            ]
            grid = QGridLayout(); grid.setSpacing(8)
            for i, (t, rows) in enumerate(panels):
                grid.addWidget(self._dense_panel(t, rows, accent),
                               i // 3, i % 3)
            for c in range(3):
                grid.setColumnStretch(c, 1)
            grid.setRowStretch(0, 1); grid.setRowStretch(1, 1)
            self._context_lay.addLayout(grid, 1)
            btns = QHBoxLayout(); btns.setSpacing(8)
            for label, target in (("AHL roster →", "ahl"),
                                  ("Lines →", "lines"),
                                  ("Roster →", "roster"),
                                  ("Hub →", "hub")):
                b = QPushButton(label)
                b.clicked.connect(
                    lambda _=False, t=target: self.navigate_to(t))
                btns.addWidget(b)
            btns.addStretch()
            self._context_lay.addLayout(btns)
        else:
            row = QHBoxLayout(); row.setSpacing(8)
            row.addWidget(self._dense_panel(
                "Farm depth (AHL top)",
                top_player_rows(self.game, 6, pool="ahl_roster"),
                accent), 1)
            row.addWidget(self._dense_panel(
                "Prospects",
                top_player_rows(self.game, 6, pool="prospects"),
                accent), 1)
            snap, _ = club_snapshot_rows(self.game)
            row.addWidget(self._dense_panel(
                "Club snapshot", snap[:6], accent), 1)
            self._context_lay.addLayout(row)

    def refresh(self):
        try:
            self._refresh_all()
            healthy = getattr(self, "_healthy", True)
            self._layout.setStretchFactor(self._cand_group,
                                          0 if healthy else 3)
            self._layout.setStretchFactor(self._context_host,
                                          1 if healthy else 1)
        except Exception as e:
            self._status.setText(f"Couldn't load recall data: {e}")
        try:
            self._render_context(getattr(self, "_healthy", True))
        except Exception as e:
            print(f"[recall] context panels failed: {e}")

    def _refresh_all(self):
        import roster_limits as _rl

        team = _user_team(self.game)
        if team is None:
            self._healthy = True
            self._cand_group.setVisible(False)
            self._banner.setText("No active team.")
            self._clear_rows()
            self._cand_count.setText("")
            self._filler_btn.setEnabled(False)
            self._filler_btn.setToolTip("No active team loaded")
            return

        sk_need, go_need = _rl.lineup_shortfall(team)

        if sk_need <= 0 and go_need <= 0:
            self._healthy = True
            self._cand_group.setVisible(False)
            self._banner.setText("LINEUP HEALTHY")
            self._sub.setText(
                "The club can dress a full 18+2 lineup. "
                "No recalls needed right now.")
            self._clear_rows()
            self._cand_count.setText("No shortfall.")
            self._filler_btn.setEnabled(False)
            self._filler_btn.setToolTip(
                "Lineup is healthy — no emergency fillers needed")
            return

        self._healthy = False
        self._cand_group.setVisible(True)
        bits = []
        if sk_need:
            bits.append(f"{sk_need} skater{'s' if sk_need != 1 else ''}")
        if go_need:
            bits.append(f"{go_need} goalie{'s' if go_need != 1 else ''}")
        self._banner.setText(f"SHORT-HANDED: {', '.join(bits)} needed "
                             "to dress a lineup")
        self._sub.setText(
            "Recall from your farm team -- same as real NHL clubs do. "
            "Emergency fill-ins stay the last resort.")

        cands = _rl.recall_candidates(team, sk_need, go_need) or []
        self._filler_btn.setEnabled(True)
        self._clear_rows()

        if not cands:
            self._cand_count.setText(
                "No recallable players on the farm -- emergency "
                "fillers are the only option.")
            self._rows.addWidget(
                QLabel("Nobody on the farm is available for recall "
                       "(injured, blocked, or ineligible)."))
            return

        shown = cands[:12]
        self._cand_count.setText(
            f"{len(shown)} candidate{'s' if len(shown) != 1 else ''} "
            "(best first)")
        for p in shown:
            self._add_candidate_row(_rl, team, p)

    def _add_candidate_row(self, _rl, team, p):
        try:
            row, lay = self._make_row()

            ovr = QLabel(str(_rl._overall(p)))
            ovr.setObjectName("section-header")
            ovr.setMinimumWidth(36)
            lay.addWidget(ovr)

            sal = _rl._player_nhl_salary(p)
            two_way = bool(safe_call(
                lambda: getattr(getattr(p, "contract", None),
                                "two_way", False), False,
                                     context="recall_picker/player_two_way"))
            fits = _rl._recall_fits_cap(team, p)

            name = _player_name(p)
            sub = (f"{_pos_str(p)} · {_fmt_salary(sal)}"
                   + (" · 2-way" if two_way else "")
                   + (" · OVER CAP" if not fits else ""))
            info = QLabel(f"{name}\n{sub}")
            info.setWordWrap(True)
            info.setMinimumHeight(36)
            style_text(info, "text_soft", 14)
            lay.addWidget(info, 1)

            btn = QPushButton("Recall")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(34)
            btn.setMinimumWidth(110)
            btn.setEnabled(bool(fits))
            btn.clicked.connect(
                lambda _checked=False, _p=p: self._do_recall(_p))
            lay.addWidget(btn)

            self._rows.insertWidget(self._rows.count() - 1, row)
        except Exception:
            pass

    # -- actions -------------------------------------------------------

    def _do_recall(self, player):
        try:
            result = self.game.call_up_to_nhl(player)
        except Exception as e:
            self._status.setText(f"Recall failed: {e}")
            return
        # GameManager returns (success, message); Tkinter's returns None.
        if isinstance(result, tuple):
            ok, msg = result
            if not ok:
                self._status.setText(f"Recall blocked: {msg or 'unknown'}")
                return
        self._status.setText(f"Recalled {_player_name(player)}.")
        self.refresh()

    def _summon_fillers(self):
        try:
            import roster_limits as _rl
            team = _user_team(self.game)
            if team is not None:
                _rl.ensure_dressed_lineup_auto(team)
            self._status.setText(
                "Emergency fill-ins summoned (league-minimum, released "
                "automatically when the lineup is healthy).")
        except Exception as e:
            self._status.setText(f"Couldn't summon fillers: {e}")
        self.refresh()
