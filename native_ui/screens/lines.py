"""Lines editor: 9-tab layout per Caleb's v0.26.13 redesign.

Tabs: OVERVIEW (read-only condensed) | LINE 1-4 | PP1 | PP2 | PK1 | PK2
Each line tab shows forwards + D pairings. Goalies on Line 1.
Save posts the complete slot map so unseen lines are preserved.

Web parity (lines.html/lines.js):
  - Auto Best / Clear / Cancel toolbar buttons (contextual per tab)
  - Player picker: search box, position filters (All/F/D/G),
    streak filters (hot/cold), sort dropdown
  - Position-fit legend (green=natural, yellow=playable, red=out of position)
  - Overview tab: condensed read-only grid of every line/unit with fit colors
  - Remove player from slot (right-click on a filled slot)
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QFrame, QGridLayout, QScrollArea, QMessageBox, QDialog, QLineEdit,
    QComboBox, QMenu, QSizePolicy, QLayout,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout, left_click
from .fog_display import (chemistry, chemistry_word, slot_label,
                          slot_short, toi_display, unit_title)
from ..widgets.player_table import PlayerTable
from ..palette import semantic
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# Position fit (mirrors web FAM table; uses engine familiarity when available)
# ---------------------------------------------------------------------------

def _pos_key(pos):
    """Normalize a position to its string key."""
    try:
        return pos.value if hasattr(pos, "value") else str(pos)
    except Exception:
        return str(pos)


def _natural_fit(primary_pos, slot_pos):
    """True when primary_pos is a natural fit for slot_pos, treating
    generic 'F'/'D' slots (e.g. PK1_F1, PP1_D1) by position group."""
    p, s = primary_pos.upper(), slot_pos.upper()
    if p == s:
        return True
    if s == "F":
        return p in ("LW", "C", "RW", "F")
    if s == "D":
        return p in ("LD", "RD", "D")
    return False


def position_fit(player, slot_id):
    """Return 'green' (natural), 'yellow' (playable), or 'red' (out of
    position) for a player in a slot. Mirrors web lines.js fitClass."""
    if player is None:
        return ""
    try:
        from position_training import get_familiarity
        slot_pos = _slot_pos(slot_id)
        primary = _pos_key(getattr(player, "primary_position", None)
                           or getattr(player, "position", None))
        if not slot_pos or not primary:
            return ""
        if _natural_fit(primary, slot_pos):
            return "green"
        fam_pos = slot_pos
        if slot_pos.upper() == "F":
            # The familiarity table has no generic 'F' key (falls back to 30
            # for everyone); use center as the representative forward slot.
            fam_pos = "C"
        fam = get_familiarity(player, fam_pos)
        return "yellow" if fam >= 60 else "red"
    except Exception:
        pass
    # Fallback: natural fit by position group, else red
    try:
        primary = _pos_key(getattr(player, "primary_position", None)
                           or getattr(player, "position", None))
        slot_pos = _slot_pos(slot_id)
        if primary and slot_pos and _natural_fit(primary, slot_pos):
            return "green"
        return "red"
    except Exception:
        return ""


def _slot_pos(slot_id):
    """'LW1' -> 'LW'; 'PP1_LW' -> 'LW'; 'D3' -> 'D';
    'PP1_D1'/'PP1_D2' -> 'D'; 'PK1_F1'/'PK2_F2' -> 'F'."""
    import re
    s = str(slot_id or "")
    m = re.match(r"^([A-Z]+)\d+$", s)
    if m:
        return m.group(1)
    # Unit prefix with numeric position suffix: strip the digits so
    # special-teams slots resolve to a generic position.
    m = re.match(r"^[A-Z]+\d+_([A-Z]+?)(\d*)$", s)
    if m:
        return m.group(1)
    return ""


def _pos_group(player):
    """'F', 'D', or 'G' for filter pills."""
    pos = _pos_key(getattr(player, "primary_position", None)
                   or getattr(player, "position", "")).upper()
    if pos == "G":
        return "G"
    if pos in ("LD", "RD", "D"):
        return "D"
    return "F"


def _fit_stylesheet(fit):
    """Border color for a slot based on position fit (palette-aware)."""
    sem = {"green": "good", "yellow": "warn", "red": "bad"}.get(fit)
    return f"border: 2px solid {semantic(sem)};" if sem else ""


def gp_played(unit):
    return any(int(getattr(p, "games_played", 0) or 0) > 0 for p in unit)


_FIT_WORD = {"green": ("✓ Natural", "good"),
             "yellow": ("! Playable", "warn"),
             "red": ("✕ Out of position", "bad")}


class LineSlot(QFrame):
    """Single player slot in a line (click to fill from roster).

    Shows name, position, OVR, age, fit as colour AND words/symbol
    (never green-only), and TOI (actual when recorded, else labelled
    projection). Right-click a filled slot to remove the player.
    """

    def __init__(self, slot_id, label, parent=None):
        super().__init__(parent)
        self.slot_id = slot_id
        self.player = None
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(82)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.setToolTip(f"{slot_label(slot_id)} — click to pick a player, "
                        "right-click to clear")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)
        self._label = QLabel(slot_label(slot_id).upper())
        self._label.setObjectName("tile-title")
        self._name = QLabel("— empty —")
        style_text(self._name, "text_strong", 15, 700)
        self._meta = QLabel("Click to pick a player")
        style_text(self._meta, "muted", 12)
        self._meta2 = QLabel("")
        style_text(self._meta2, "muted2", 12)
        layout.addWidget(self._label)
        layout.addWidget(self._name)
        layout.addWidget(self._meta)
        layout.addWidget(self._meta2)

    def _on_context_menu(self, pos):
        if self.player is None:
            return
        menu = QMenu(self)
        remove_action = menu.addAction("Remove player from slot")
        profile_action = menu.addAction("View profile")
        chosen = menu.exec(self.mapToGlobal(pos))
        parent = self.parent()
        while parent and not hasattr(parent, "on_slot_changed"):
            parent = parent.parent()
        if chosen == remove_action:
            self.clear()
            if parent and hasattr(parent, "on_slot_changed"):
                parent.on_slot_changed()
        elif chosen == profile_action and parent is not None:
            opener = getattr(parent, "_open_profile", None)
            if callable(opener):
                opener(self.player)

    def set_player(self, player):
        self.player = player
        if player:
            self._name.setText(getattr(player, "full_name", "?"))
            pos = _pos_key(getattr(player, "primary_position", None)
                           or getattr(player, "position", "?")).upper()
            ovr = int(round(_player_overall(player)))
            age = getattr(player, "age", "?")
            fit = position_fit(player, self.slot_id)
            word, sem = _FIT_WORD.get(fit, ("", ""))
            toi, actual = toi_display(player, self.slot_id)
            gp = int(getattr(player, "games_played", 0) or 0)
            pts = int(getattr(player, "points", 0) or 0)
            self._meta.setText(
                f"{pos} · {ovr} OVR · Age {age} · {word}")
            style_text(self._meta, semantic(sem) if sem else "muted", 12, 700)
            toi_label = "TOI" if actual else "Proj. TOI"
            self._meta2.setText(
                f"{toi_label} {toi} · GP {gp} · {pts} pts")
        else:
            self._name.setText("— empty —")
            self._meta.setText("Click to pick a player")
            style_text(self._meta, "muted", 12)
            self._meta2.setText("")
        self._update_fit_style()

    def _update_fit_style(self):
        fit = position_fit(self.player, self.slot_id)
        self.setStyleSheet(_fit_stylesheet(fit))

    def clear(self):
        self.set_player(None)



def _player_overall(p):
    """100-scale overall (overall_rating when available; raw overall
    can be a 0-1 fraction on fresh players)."""
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = float(fn())
            if v:
                return v
        v = float(getattr(p, "overall", 0) or 0)
        return v * 100.0 if 0 < v <= 1.5 else v
    except Exception:
        return 0.0


def _auto_pick_slots(slot_ids, all_players, used_ids):
    """{slot_id: player} best-available picks; used_ids mutated.

    Prefer natural position, fall back to best overall; skip players
    already dressed in the same situation group (used_ids).
    """
    def _is_goalie(pl):
        return _pos_key(getattr(pl, "primary_position", None)
                        or getattr(pl, "position", "")).upper() == "G"

    skaters = sorted([pl for pl in all_players if not _is_goalie(pl)],
                     key=_player_overall, reverse=True)
    goalies = sorted([pl for pl in all_players if _is_goalie(pl)],
                     key=_player_overall, reverse=True)

    def _pid(pl):
        return str(getattr(pl, "id", id(pl)))

    def pick_skater(want_pos):
        want = want_pos.upper()

        def _matches(pl):
            ppos = _pos_key(getattr(pl, "primary_position", None)
                            or getattr(pl, "position", "")).upper()
            if ppos == want:
                return True
            if want == "D" and ppos in ("LD", "RD", "D"):
                return True
            if want == "F" and ppos in ("LW", "C", "RW", "F"):
                return True
            if want in ("LD", "RD") and ppos == "D":
                return True
            return False

        for pl in skaters:
            if _pid(pl) not in used_ids and _matches(pl):
                used_ids.add(_pid(pl))
                return pl
        for pl in skaters:
            if _pid(pl) not in used_ids:
                used_ids.add(_pid(pl))
                return pl
        return None

    out = {}
    for slot_id in slot_ids:
        want = _slot_pos(slot_id)
        if want == "G":
            pick = None
            for pl in goalies:
                if _pid(pl) not in used_ids:
                    used_ids.add(_pid(pl))
                    pick = pl
                    break
            out[slot_id] = pick
        else:
            out[slot_id] = pick_skater(want)
    return out


def build_auto_lineup(players):
    """Complete native slot map for a roster (ES + PP + PK + goalies).

    Used to auto-populate lines at career start / first Lines visit so a
    new GM never lands on four empty lines. Players may repeat across
    situation groups (ES+PP, PP+PK), never within one.
    """
    players = list(players or [])
    if not players:
        return {}
    out = {}
    for tab_ids in (("line1", "line2", "line3", "line4"),
                    ("pp1", "pp2"), ("pk1", "pk2")):
        used = set()
        for tab_id in tab_ids:
            slot_ids = [sid for sid, _ in LineEditorTab.SLOTS[tab_id]]
            out.update(_auto_pick_slots(slot_ids, players, used))
    return out


def auto_populate_team_lines(team):
    """Fill team.lineup with Auto Best when it is completely empty.

    Returns True when it populated. Never overwrites an existing (even
    partial) lineup -- that is the GM's own work. Writes both native
    and sim keys, exactly like LinesScreen._save.
    """
    try:
        if team is None:
            return False
        if getattr(team, "_lines_cleared_by_gm", False):
            return False  # GM emptied the lines on purpose; respect it
        lineup = getattr(team, "lineup", None)
        if lineup and any(v is not None for v in lineup.values()):
            return False
        players = list(getattr(team, "roster", None) or [])
        slot_map = build_auto_lineup(players)
        if not any(slot_map.values()):
            return False
        merged = dict(slot_map)
        merged.update(LinesScreen._to_sim_format(slot_map))
        team.lineup = merged
        return True
    except Exception as e:
        print(f"[lines] auto-populate failed: {e}")
        return False


class LineEditorTab(QWidget):
    """Editable tab for a single line (forwards + defense)."""

    # Slot definitions per tab
    SLOTS = {
        "line1": [("LW1", "Left Wing"), ("C1", "Center"), ("RW1", "Right Wing"),
                  ("D1", "Defense"), ("D2", "Defense"),
                  ("G1", "Starter"), ("G2", "Backup")],
        "line2": [("LW2", "Left Wing"), ("C2", "Center"), ("RW2", "Right Wing"),
                  ("D3", "Defense"), ("D4", "Defense")],
        "line3": [("LW3", "Left Wing"), ("C3", "Center"), ("RW3", "Right Wing"),
                  ("D5", "Defense"), ("D6", "Defense")],
        "line4": [("LW4", "Left Wing"), ("C4", "Center"), ("RW4", "Right Wing")],
        "pp1": [("PP1_LW", "Left Wing"), ("PP1_C", "Center"),
                ("PP1_RW", "Right Wing"), ("PP1_D1", "Defense"),
                ("PP1_D2", "Defense")],
        "pp2": [("PP2_LW", "Left Wing"), ("PP2_C", "Center"),
                ("PP2_RW", "Right Wing"), ("PP2_D1", "Defense"),
                ("PP2_D2", "Defense")],
        "pk1": [("PK1_F1", "Forward"), ("PK1_F2", "Forward"),
                ("PK1_D1", "Defense"), ("PK1_D2", "Defense")],
        "pk2": [("PK2_F1", "Forward"), ("PK2_F2", "Forward"),
                ("PK2_D1", "Defense"), ("PK2_D2", "Defense")],
    }

    def __init__(self, tab_id, title, game, parent=None):
        super().__init__(parent)
        self.tab_id = tab_id
        self.game = game
        self._slots = {}
        self._on_change = None  # callback set by LinesScreen
        self._roster_provider = None   # () -> roster players
        self._dressed_provider = None  # () -> ids dressed in this group
        self._open_profile = None      # (player) -> profile

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(10, 8, 10, 8)

        header = QLabel(unit_title(tab_id).upper())
        header.setObjectName("section-header")
        layout.addWidget(header)

        grid = QGridLayout()
        grid.setSpacing(8)
        for i, (slot_id, label) in enumerate(self.SLOTS.get(tab_id, [])):
            slot = LineSlot(slot_id, label)
            slot.mousePressEvent = left_click(lambda s=slot: self._on_slot_click(s))
            row, col = divmod(i, 3)
            grid.addWidget(slot, row, col)
            self._slots[slot_id] = slot
        layout.addLayout(grid)

        # Fit legend: symbol + words, not colour alone.
        legend = QHBoxLayout()
        legend.setSpacing(8)
        legend.addWidget(QLabel("Fit:"))
        from native_ui.palette import semantic as _sem
        for color, text in ((_sem("good"), "✓ Natural position"),
                            (_sem("warn"), "! Playable"),
                            (_sem("bad"), "✕ Out of position")):
            lbl = QLabel(text)
            style_text(lbl, color, 12, 700)
            legend.addWidget(lbl)
        legend.addStretch()
        hint = QLabel("Click a slot to pick · right-click to clear/profile")
        style_text(hint, "faint", 11)
        legend.addWidget(hint)
        layout.addLayout(legend)

        # Unit summary + not-dressed panel fill what was ~35% empty
        # bottom (defect 9) with chemistry/OVR/TOI and real scratches.
        panels = QHBoxLayout()
        panels.setSpacing(8)
        self._summary_frame = QFrame()
        self._summary_frame.setObjectName("tile")
        self._summary_lay = QVBoxLayout(self._summary_frame)
        self._summary_lay.setContentsMargins(10, 6, 10, 6)
        panels.addWidget(self._summary_frame, 3)
        self._scratch_frame = QFrame()
        self._scratch_frame.setObjectName("tile")
        self._scratch_lay = QVBoxLayout(self._scratch_frame)
        self._scratch_lay.setContentsMargins(10, 6, 10, 6)
        panels.addWidget(self._scratch_frame, 2)
        layout.addLayout(panels, 1)

    # -- unit summary / scratches -------------------------------------------
    def _situation(self):
        if self.tab_id.startswith("pp"):
            return "pp"
        if self.tab_id.startswith("pk"):
            return "pk"
        return "ev"

    def _unit_players(self):
        """Skaters who define this unit's chemistry (goalies excluded;
        on ES tabs the forward line, pair shown separately)."""
        out = []
        for sid, slot in self._slots.items():
            if slot.player is None or sid in ("G1", "G2"):
                continue
            if self._situation() == "ev" and sid.startswith("D"):
                continue
            out.append(slot.player)
        return out

    def refresh_summary(self):
        try:
            self._refresh_summary()
        except Exception as e:
            print(f"[lines] summary failed: {e}")

    def _refresh_summary(self):
        clear_layout(self._summary_lay)
        clear_layout(self._scratch_lay)
        title = QLabel(f"{unit_title(self.tab_id).upper()} — UNIT READ")
        title.setObjectName("tile-title")
        self._summary_lay.addWidget(title)
        unit = self._unit_players()
        team = getattr(self.game, "user_team", None)
        score, hook, why = chemistry(unit, self._situation(), team)
        if unit:
            avg = round(sum(_player_overall(p) for p in unit) / len(unit))
            toi_bits = []
            for sid, slot in self._slots.items():
                if slot.player is not None and sid not in ("G1", "G2"):
                    toi, actual = toi_display(slot.player, sid)
                    toi_bits.append(toi)
            chem = (f"Chemistry <b>{score}</b> ({chemistry_word(score)}, "
                    f"{hook})" if score is not None else "Chemistry —")
            head = QLabel(
                f"Unit OVR <b>{avg}</b>  ·  {chem}  ·  "
                f"{'TOI' if toi_bits and gp_played(unit) else 'Proj. TOI'} "
                f"{' / '.join(toi_bits)}")
            head.setWordWrap(True)
            self._summary_lay.addWidget(head)
            why_lbl = QLabel(why)
            why_lbl.setWordWrap(True)
            style_text(why_lbl, "muted", 12)
            self._summary_lay.addWidget(why_lbl)
            # Per-player line: name (clickable) · OVR · fit word · TOI
            for sid, slot in self._slots.items():
                p = slot.player
                if p is None:
                    continue
                fit = position_fit(p, sid)
                word = _FIT_WORD.get(fit, ("", ""))[0]
                toi, actual = toi_display(p, sid)
                btn = QPushButton(
                    f"{slot_short(sid)}  {getattr(p, 'full_name', '?')}  ·  "
                    f"{int(round(_player_overall(p)))} OVR  ·  {word}  ·  "
                    f"{'TOI' if actual else 'Proj. TOI'} {toi}")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet("text-align:left;")
                btn.clicked.connect(
                    lambda _c=False, _p=p: self._open_profile
                    and self._open_profile(_p))
                self._summary_lay.addWidget(btn)
        else:
            empty = QLabel("No players dressed in this unit yet — "
                           "click a slot above or use Auto Best.")
            empty.setWordWrap(True)
            self._summary_lay.addWidget(empty)
        self._summary_lay.addStretch()

        stitle = QLabel("NOT DRESSED IN THIS SITUATION")
        stitle.setObjectName("tile-title")
        self._scratch_lay.addWidget(stitle)
        roster = []
        if self._roster_provider is not None:
            roster = list(self._roster_provider() or [])
        dressed = set()
        if self._dressed_provider is not None:
            dressed = set(self._dressed_provider() or set())
        else:
            dressed = {str(getattr(s.player, "id", ""))
                       for s in self._slots.values() if s.player}
        scratches = [p for p in roster
                     if str(getattr(p, "id", "")) not in dressed]
        scratches.sort(key=_player_overall, reverse=True)
        if scratches:
            for p in scratches[:10]:
                pos = _pos_key(getattr(p, "primary_position", None)
                               or getattr(p, "position", "?")).upper()
                btn = QPushButton(
                    f"{getattr(p, 'full_name', '?')}  ·  {pos}  ·  "
                    f"{int(round(_player_overall(p)))} OVR")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet("text-align:left;")
                btn.clicked.connect(
                    lambda _c=False, _p=p: self._open_profile
                    and self._open_profile(_p))
                self._scratch_lay.addWidget(btn)
            if len(scratches) > 10:
                more = QLabel(f"+ {len(scratches) - 10} more on the roster")
                style_text(more, "faint", 11)
                self._scratch_lay.addWidget(more)
        else:
            none = QLabel("Everyone on the roster is dressed here.")
            none.setWordWrap(True)
            self._scratch_lay.addWidget(none)
        self._scratch_lay.addStretch()

    def on_slot_changed(self):
        """Called when a slot is cleared via right-click."""
        if self._on_change:
            self._on_change()

    def _on_slot_click(self, slot):
        # Emit signal to parent to open roster picker (pass this tab so the
        # duplicate guard can scope to the tab's situation group)
        parent = self.parent()
        while parent and not hasattr(parent, "open_roster_picker"):
            parent = parent.parent()
        if parent:
            parent.open_roster_picker(slot, self)

    def get_slot_map(self):
        """Return {slot_id: player} for saving."""
        return {sid: s.player for sid, s in self._slots.items()}

    def load_slot_map(self, slot_map):
        for sid, slot in self._slots.items():
            slot.set_player(slot_map.get(sid))
        self.refresh_summary()

    def clear_slots(self):
        """Empty all slots on this tab."""
        for slot in self._slots.values():
            slot.clear()
        if self._on_change:
            self._on_change()

    def auto_best(self, all_players, used_ids):
        """Fill this tab's slots with the best available players."""
        picks = _auto_pick_slots(list(self._slots), all_players, used_ids)
        for slot_id, slot in self._slots.items():
            slot.set_player(picks.get(slot_id))
        if self._on_change:
            self._on_change()


class LinesScreen(BaseScreen):
    title = "Lines"

    TAB_ORDER = [
        ("overview", "OVERVIEW"),
        ("line1", "LINE 1"),
        ("line2", "LINE 2"),
        ("line3", "LINE 3"),
        ("line4", "LINE 4"),
        ("pp1", "PP1"),
        ("pp2", "PP2"),
        ("pk1", "PK1"),
        ("pk2", "PK2"),
    ]

    # Situation groups: tabs within a group are never deployed at the same
    # time as each other (only one ES line / one PP unit / one PK unit is on
    # the ice at once), so a player may not appear twice inside one group.
    # Players MAY appear across groups (ES line + PP unit, PP + PK, ...):
    # the engine's own default lineup dresses its best forwards on both an
    # ES line and PP1, and _get_on_ice only ever dresses one unit per group.
    SITUATION_GROUPS = {
        "es": ("line1", "line2", "line3", "line4"),
        "pp": ("pp1", "pp2"),
        "pk": ("pk1", "pk2"),
    }

    def __init__(self, game, main_window, parent=None):
        # Defaults before _build_body: tabs.currentChanged fires during
        # addTab, before the toolbar exists -- _update_toolbar read
        # _auto_btn off a half-built screen (audit crash). getattr
        # guard existed; explicit defaults make it structural.
        self._auto_btn = None
        self._clear_btn = None
        self._cancel_btn = None
        self._line_tabs = {}
        self._overview_label = None
        self._saved_snapshot = {}
        super().__init__(game, main_window, parent)

    def _build_body(self):
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self._layout.addWidget(self.tabs, 1)

        # Overview tab — real widget grid (Qt rich-text tables ignore
        # cell widths: PP defense cells squeezed to slivers).
        overview_scroll = QScrollArea()
        overview_scroll.setWidgetResizable(True)
        overview_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self._overview_host = QWidget()
        self._overview_lay = QVBoxLayout(self._overview_host)
        # SetMinimumSize: first layout pass must size content past the
        # viewport instead of squeezing footer panels into thin lines
        # (hub cycle2 NOT DRESSED collapse, same root as staff/tactics).
        self._overview_lay.setSizeConstraint(QLayout.SetMinimumSize)
        self._overview_lay.setContentsMargins(10, 8, 10, 8)
        self._overview_lay.setSpacing(4)
        self._overview_label = QLabel("Loading overview…")
        self._overview_lay.addWidget(self._overview_label)
        overview_scroll.setWidget(self._overview_host)
        self.tabs.addTab(overview_scroll, "OVERVIEW")

        # Editable line tabs
        self._line_tabs = {}
        for tab_id, title in self.TAB_ORDER[1:]:
            tab = LineEditorTab(tab_id, title, self.game)
            tab._on_change = self._on_slots_changed
            tab._roster_provider = lambda: list(
                getattr(getattr(self.game, "user_team", None),
                        "roster", None) or [])
            tab._dressed_provider = (
                lambda _tid=tab_id: self._group_dressed_ids(_tid))
            tab._open_profile = self._open_profile
            self.tabs.addTab(tab, title)
            self._line_tabs[tab_id] = tab

        # Snapshot for Cancel (revert unsaved changes)
        self._saved_snapshot = {}

        # Toolbar: Auto Best / Clear / Cancel / Save (web parity)
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self._auto_btn = QPushButton("Auto Best")
        self._auto_btn.setToolTip("Fill this tab with the best available players")
        self._auto_btn.setCursor(Qt.PointingHandCursor)
        self._auto_btn.clicked.connect(self._auto_best)
        btn_row.addWidget(self._auto_btn)

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setToolTip("Empty this tab's slots")
        self._clear_btn.setCursor(Qt.PointingHandCursor)
        self._clear_btn.clicked.connect(self._clear_tab)
        btn_row.addWidget(self._clear_btn)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setToolTip("Revert unsaved changes")
        self._cancel_btn.setCursor(Qt.PointingHandCursor)
        self._cancel_btn.clicked.connect(self._cancel_edits)
        btn_row.addWidget(self._cancel_btn)

        save_btn = QPushButton("Save Lines")
        save_btn.setObjectName("primary-btn")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)
        self._layout.addLayout(btn_row)

        self._update_toolbar()

    def _on_tab_changed(self, index):
        """Refresh overview when switching to it; update toolbar state."""
        self._update_toolbar()
        if index == 0:
            self._render_overview()

    def _update_toolbar(self):
        """Auto Best works everywhere (Overview = all lines/units).
        Clear/Cancel are per-tab edits, so on Overview they disable
        with the reason in the tooltip instead of silently greying."""
        is_overview = self.tabs.currentIndex() == 0
        auto = getattr(self, "_auto_btn", None)
        if auto is not None:
            auto.setEnabled(True)
            auto.setText("Auto Best (All Lines)" if is_overview
                         else "Auto Best")
            auto.setToolTip(
                "Fill every line and unit with the best available "
                "players, then Save Lines" if is_overview else
                "Fill this tab with the best available players")
        for attr, verb in (("_clear_btn", "Clear"),
                           ("_cancel_btn", "Cancel")):
            btn = getattr(self, attr, None)
            if btn is None:  # tab signal can fire during build
                continue
            btn.setEnabled(not is_overview)
            btn.setToolTip(
                f"{verb} edits one tab at a time — open a LINE/PP/PK "
                "tab first" if is_overview else
                ("Empty this tab's slots" if verb == "Clear"
                 else "Revert unsaved changes"))

    def _current_tab(self):
        idx = self.tabs.currentIndex()
        if idx <= 0:
            return None
        tab_id = self.TAB_ORDER[idx][0]
        return self._line_tabs.get(tab_id)

    def _group_dressed_ids(self, tab_id):
        ids = set()
        for tid in self._group_tab_ids(tab_id):
            tab = self._line_tabs.get(tid)
            if tab is None:
                continue
            for player in tab.get_slot_map().values():
                if player is not None:
                    ids.add(str(getattr(player, "id", id(player))))
        return ids

    def _open_profile(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _on_slots_changed(self):
        """A slot was filled or cleared — refresh summaries/overview."""
        for tab in self._line_tabs.values():
            tab.refresh_summary()
        if self.tabs.currentIndex() == 0:
            self._render_overview()

    def _situation_group(self, tab_id):
        """Situation group ('es', 'pp', 'pk') for a tab_id, or None."""
        for group, tabs in self.SITUATION_GROUPS.items():
            if tab_id in tabs:
                return group
        return None

    def _group_tab_ids(self, tab_id):
        """Tab IDs in the same situation group as tab_id (inclusive)."""
        group = self._situation_group(tab_id)
        if group is None:
            return (tab_id,)
        return self.SITUATION_GROUPS[group]

    def _tab_id_for_slot(self, slot):
        """Find which tab a LineSlot belongs to (by identity)."""
        for tab_id, tab in self._line_tabs.items():
            if slot in tab._slots.values():
                return tab_id
        return None

    def _all_dressed_ids(self, exclude_tab=None):
        """Player IDs dressed in the same situation group as exclude_tab.

        Only tabs that could be deployed simultaneously with exclude_tab
        count as "used" — a player on an ES line is still available for a
        PP unit, mirroring the engine (its default lineup dresses the best
        forwards on both an ES line and PP1).
        """
        group_tabs = (self._group_tab_ids(exclude_tab)
                      if exclude_tab else tuple(self._line_tabs))
        ids = set()
        for tab_id in group_tabs:
            if tab_id == exclude_tab:
                continue
            tab = self._line_tabs.get(tab_id)
            if tab is None:
                continue
            for player in tab.get_slot_map().values():
                if player is not None:
                    ids.add(str(getattr(player, "id", id(player))))
        return ids

    def _find_dressed_slot(self, player_id, exclude_slot=None, tab_id=None):
        """Return the slot_id where player_id is dressed, or None.

        Only searches tabs in the same situation group as tab_id: a player
        may skate on an ES line and a PP unit (or PP and PK), but never
        twice within one group. exclude_slot: a LineSlot whose own occupant
        is ignored, so re-picking the player already in the target slot is
        a no-op rather than a duplicate.
        """
        if tab_id is None and exclude_slot is not None:
            tab_id = self._tab_id_for_slot(exclude_slot)
        group_tabs = (self._group_tab_ids(tab_id)
                      if tab_id else tuple(self._line_tabs))
        for tid in group_tabs:
            tab = self._line_tabs.get(tid)
            if tab is None:
                continue
            for sid, s in tab._slots.items():
                if exclude_slot is not None and s is exclude_slot:
                    continue
                p = s.player
                if p is not None and str(getattr(p, "id", id(p))) == player_id:
                    return sid
        return None

    def _auto_best(self):
        """Fill the current tab — or, from Overview, every tab."""
        try:
            team = getattr(self.game, "user_team", None)
            if not team:
                modal.warning(
                    self, "Lines",
                    "No team loaded — start or load a career first "
                    "(Game > Setup Wizard).")
                return
            players = list(getattr(team, "roster", None) or [])
            if not players:
                modal.warning(
                    self, "Lines",
                    "Your roster is empty, so there is nobody to dress. "
                    "Call players up from the AHL or sign free agents.")
                return
            tab = self._current_tab()
            if tab is None:  # Overview: all lines/units, group-aware
                slot_map = build_auto_lineup(players)
                for t in self._line_tabs.values():
                    for sid, slot in t._slots.items():
                        slot.set_player(slot_map.get(sid))
                self._render_overview()
                modal.information(
                    self, "Lines",
                    "Auto Best applied to all lines and units — "
                    "review the fits, then Save Lines.")
                return
            # Free this tab's own slots so its players are re-pickable
            used = self._all_dressed_ids(exclude_tab=tab.tab_id)
            tab.auto_best(players, used)
            modal.information(
                self, "Lines",
                f"Auto Best applied to {unit_title(tab.tab_id)} — "
                "review the fits, then Save Lines.")
        except Exception as e:
            modal.warning(self, "Lines", f"Auto Best failed: {e}")

    def _clear_tab(self):
        """Empty all slots on the current tab."""
        tab = self._current_tab()
        if tab is None:
            return
        tab.clear_slots()

    def _cancel_edits(self):
        """Revert all tabs to the last saved snapshot."""
        try:
            for tab_id, tab in self._line_tabs.items():
                snap = self._saved_snapshot.get(tab_id, {})
                tab.load_slot_map(snap)
            self._render_overview()
            modal.information(self, "Lines", "Changes reverted.")
        except Exception as e:
            modal.warning(self, "Lines", f"Cancel failed: {e}")

    def _take_snapshot(self):
        """Snapshot current slot assignments for Cancel."""
        self._saved_snapshot = {
            tab_id: dict(tab.get_slot_map())
            for tab_id, tab in self._line_tabs.items()
        }

    def open_roster_picker(self, slot, tab=None):
        """Open a dialog to pick a player for the slot.

        Web parity: search box, position filter pills (All/F/D/G),
        streak filters (hot/cold), sort dropdown. tab is the LineEditorTab
        the slot belongs to (used to scope the duplicate guard).
        """
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Select player — {slot_label(slot.slot_id)}")
        dlg.setMinimumSize(760, 560)
        layout = QVBoxLayout(dlg)

        # --- Search ---
        search = QLineEdit()
        search.setPlaceholderText("Search players…")
        search.setClearButtonEnabled(True)
        layout.addWidget(search)

        # --- Filter pills: All / F / D / G / Hot / Cold ---
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_btns = {}
        self._picker_filter = "ALL"

        def _set_filter(f):
            self._picker_filter = f
            for key, btn in filter_btns.items():
                btn.setChecked(key == f)  # chip-btn :checked style
            _apply_filters()

        for key, label, tip in [
            ("ALL", "All", "All players"),
            ("F", "F", "Forwards"),
            ("D", "D", "Defense"),
            ("G", "G", "Goalies"),
            ("HOT", "🔥", "Players on a 3+ game point streak"),
            ("COLD", "❄️", "Scoreless drought"),
        ]:
            btn = QPushButton(label)
            btn.setObjectName("chip-btn")
            btn.setToolTip(tip)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c=False, k=key: _set_filter(k))
            filter_row.addWidget(btn)
            filter_btns[key] = btn
        filter_btns["ALL"].setChecked(True)
        filter_row.addStretch()
        layout.addLayout(filter_row)

        # --- Sort dropdown ---
        sort_row = QHBoxLayout()
        sort_row.addWidget(QLabel("Sort:"))
        sort_box = QComboBox()
        sort_box.addItems(["Overall", "Points", "Hot streak",
                           "Age (youngest)", "Name"])
        sort_row.addWidget(sort_box)
        sort_row.addStretch()
        layout.addLayout(sort_row)

        # --- Player table ---
        table = PlayerTable()
        table.set_main_window(self.main_window)
        layout.addWidget(table, 1)

        # Roster pool
        try:
            team = getattr(self.game, "user_team", None)
            all_players = list(getattr(team, "roster", None) or []) if team else []
        except Exception:
            all_players = []

        def _points(p):
            try:
                return float(getattr(p, "goals", 0) or 0) + float(
                    getattr(p, "assists", 0) or 0)
            except Exception:
                return 0

        def _streak(p):
            try:
                return int(getattr(p, "current_point_streak", 0) or 0)
            except Exception:
                return 0

        def _apply_filters():
            q = search.text().strip().lower()
            f = self._picker_filter
            result = []
            for p in all_players:
                # Position / streak filter
                if f == "F" and _pos_group(p) != "F":
                    continue
                if f == "D" and _pos_group(p) != "D":
                    continue
                if f == "G" and _pos_group(p) != "G":
                    continue
                if f == "HOT" and _streak(p) < 3:
                    continue
                if f == "COLD" and _streak(p) > 0:
                    continue
                # Search filter
                if q and q not in str(
                        getattr(p, "full_name", "")).lower():
                    continue
                result.append(p)
            # Sort
            mode = sort_box.currentText()
            if mode == "Points":
                result.sort(key=lambda p: (_points(p),
                                           float(getattr(p, "overall", 0) or 0)),
                            reverse=True)
            elif mode == "Hot streak":
                result.sort(key=lambda p: (_streak(p), _points(p)),
                            reverse=True)
            elif mode == "Age (youngest)":
                result.sort(key=lambda p: float(getattr(p, "age", 99) or 99))
            elif mode == "Name":
                result.sort(key=lambda p: str(getattr(p, "full_name", "")))
            else:  # Overall
                result.sort(key=lambda p: float(getattr(p, "overall", 0) or 0),
                            reverse=True)
            table.set_players(result)

        search.textChanged.connect(lambda _t: _apply_filters())
        sort_box.currentTextChanged.connect(lambda _t: _apply_filters())
        _apply_filters()

        # Show current slot fit hint
        hint = QLabel(
            "Tip: fit is shown as colour plus words — ✓ natural, "
            "! playable, ✕ out of position.")
        style_text(hint, "muted", 12)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        def _pick(player):
            # One player, one slot per situation group: a player may skate
            # on an ES line and a PP unit (or PP and PK), but never twice
            # in the same group. Re-picking the player already in this slot
            # is a no-op, not a duplicate.
            if player is not None:
                pid = str(getattr(player, "id", id(player)))
                cur = slot.player
                cur_pid = (str(getattr(cur, "id", id(cur)))
                           if cur is not None else None)
                if pid != cur_pid:
                    tab_id = tab.tab_id if tab is not None else None
                    dup_slot = self._find_dressed_slot(
                        pid, exclude_slot=slot, tab_id=tab_id)
                    if dup_slot:
                        modal.warning(
                            dlg, "Lines",
                            f"{getattr(player, 'full_name', '?')} is already "
                            f"dressed at {slot_label(dup_slot)} — one player per "
                            f"situation group.")
                        return
            slot.set_player(player)
            self._on_slots_changed()
            dlg.accept()

        table.player_clicked.connect(_pick)
        modal.exec_dialog(dlg)

    def _save(self):
        """Save the complete slot map (all tabs) so unseen lines are preserved."""
        try:
            full_map = {}
            for tab_id, tab in self._line_tabs.items():
                full_map.update(tab.get_slot_map())
            # One player, one slot per situation group: validate each group
            # separately. The picker rejects duplicates at selection time;
            # this guards against tampered or programmatically-built state.
            # Cross-group reuse (ES + PP, PP + PK) is legal — only duplicates
            # within a simultaneously-deployable group are rejected.
            dupes = []
            for group, tab_ids in self.SITUATION_GROUPS.items():
                seen = {}
                for tab_id in tab_ids:
                    tab = self._line_tabs.get(tab_id)
                    if tab is None:
                        continue
                    for sid, player in tab.get_slot_map().items():
                        if player is None:
                            continue
                        pid = str(getattr(player, "id", id(player)))
                        if pid in seen:
                            dupes.append((getattr(player, "full_name", "?"),
                                          seen[pid], sid, group))
                        else:
                            seen[pid] = sid
            if dupes:
                details = "; ".join(
                    f"{name} on {a} and {b} ({group})"
                    for name, a, b, group in dupes)
                modal.warning(
                    self, "Lines",
                    f"Cannot save: duplicate assignments — {details}. "
                    "One player per situation group.")
                return
            # Convert native slot IDs (LW1, C1, RW1) to sim format (F1_LW, F1_C, F1_RW)
            # The sim reads F1_LW..F4_RW / D1_L..D3_R / G1..G2 keys
            sim_map = self._to_sim_format(full_map)
            # Save to game: user_team.lineup (both formats for compatibility)
            user_team = getattr(self.game, "user_team", None)
            if user_team is not None:
                # Merge: keep native keys for load-back, add sim keys for the engine
                merged = dict(full_map)
                merged.update(sim_map)
                user_team.lineup = merged
                # Saving a completely empty lineup is a deliberate
                # clear: don't auto-refill it on the next visit.
                user_team._lines_cleared_by_gm = not any(
                    v is not None for v in full_map.values())
            self._take_snapshot()
            self._render_overview()
            modal.information(self, "Lines", "Lines saved.")
        except Exception as e:
            modal.warning(self, "Lines", f"Save failed: {e}")

    @staticmethod
    def _to_sim_format(slot_map):
        """Convert native slot IDs to sim-readable F1_LW format."""
        import re
        sim = {}
        # LW1 -> F1_LW, C1 -> F1_C, RW1 -> F1_RW
        for slot_id, player in slot_map.items():
            if not player:
                continue
            m = re.match(r'^(LW|C|RW)(\d+)$', slot_id)
            if m:
                pos, num = m.groups()
                sim[f'F{num}_{pos}'] = player
                continue
            # D1, D2 -> D1_L, D1_R (pair them)
            m = re.match(r'^D(\d+)$', slot_id)
            if m:
                num = int(m.group(1))
                pair = (num + 1) // 2  # D1,D2 -> D1 pair; D3,D4 -> D2 pair
                side = 'L' if num % 2 == 1 else 'R'
                sim[f'D{pair}_{side}'] = player
                continue
            # G1/G2 -> G1/G2 (flat keys the sim reads; G2 is the backup —
            # web parity: web_ui writes both flat G1/G2 keys)
            if slot_id in ('G1', 'G2'):
                sim[slot_id] = player
                continue
            # PP/PK slots: PP1_LW -> PP1_F_LW, PP1_D1 -> PP1_D_L, PK1_F1 -> PK1_F_L
            m = re.match(r'^(PP\d+|PK\d+)_(LW|C|RW|D\d+|F\d+|G)$', slot_id)
            if m:
                unit, pos = m.groups()
                if pos in ('LW', 'C', 'RW'):
                    sim[f'{unit}_F_{pos}'] = player
                elif pos.startswith('D'):
                    dnum = int(pos[1:])
                    side = 'L' if dnum % 2 == 1 else 'R'
                    sim[f'{unit}_D_{side}'] = player
                elif pos.startswith('F'):
                    sim[f'{unit}_{pos}'] = player
                elif pos == 'G':
                    sim[f'{unit}_G'] = player
                continue
        return sim

    def refresh(self):
        """Load current lines from game object."""
        try:
            user_team = getattr(self.game, "user_team", None)
            if user_team is None:
                self._render_overview()
                return
            # First visit / fresh career: never land on empty lines.
            self._auto_populated = auto_populate_team_lines(user_team)
            lineup = getattr(user_team, "lineup", None)
            if not lineup:
                self._render_overview()
                return
            # Populate slots from saved lineup using the tab's _slots dict
            for tab_id, tab in self._line_tabs.items():
                slots = getattr(tab, "_slots", {})
                for slot_id, slot in slots.items():
                    # Try direct match, then sim-key fallback (F1_LW -> LW1)
                    player = lineup.get(slot_id)
                    if player is None:
                        # Try converting sim key to native key
                        native_key = self._sim_to_native_key(slot_id)
                        if native_key:
                            player = lineup.get(native_key)
                    try:
                        slot.set_player(player)
                    except Exception:
                        pass
            self._take_snapshot()
            for tab in self._line_tabs.values():
                tab.refresh_summary()
            # Update overview tab
            self._render_overview()
        except Exception:
            pass

    def _sim_to_native_key(self, sim_key):
        """Convert sim key (F1_LW) to native key (LW1)."""
        import re
        m = re.match(r'^F(\d+)_(LW|C|RW)$', sim_key)
        if m:
            num, pos = m.groups()
            return f'{pos}{num}'
        m = re.match(r'^D(\d+)_(L|R)$', sim_key)
        if m:
            num, side = m.groups()
            # D1_L -> D1, D1_R -> D2, D2_L -> D3, etc.
            base = (int(num) - 1) * 2 + (1 if side == 'L' else 2)
            return f'D{base}'
        if sim_key in ('G1', 'G2'):
            return sim_key
        return None

    def _render_overview(self):
        """Overview: every unit with human slot labels, OVR, fit as
        colour+symbol+word, unit chemistry and TOI (defect 9: slot
        codes leaked, no overalls/chemistry/TOI, green-only)."""
        try:
            lay = getattr(self, "_overview_lay", None)
            if lay is None:
                return
            clear_layout(lay)
            slot_map = {}
            for tab in self._line_tabs.values():
                slot_map.update(tab.get_slot_map())
            team = getattr(self.game, "user_team", None)
            try:
                from native_ui.team_colors import colors
                tc = colors(getattr(team, "team_name", "") if team else "")
            except Exception:
                tc = {"primary": TOKENS["accent"],
                      "secondary": TOKENS["accent"],
                      "on_primary": "#fff", "abbr": ""}

            def _section(title):
                lab = QLabel(title)
                style_text(lab, "text_strong", 12, 900,
                           extra=f"border-bottom:2px solid "
                                 f"{tc['secondary']}; padding:6px 2px 3px 2px;")
                lay.addWidget(lab)

            def _cell(slot_id, player, compact=False):
                frame = QFrame()
                frame.setObjectName("tile")
                frame.setMinimumWidth(0)
                frame.setSizePolicy(QSizePolicy.Ignored,
                                    QSizePolicy.Preferred)
                fl = QVBoxLayout(frame)
                fl.setContentsMargins(8, 4, 8, 4)
                fl.setSpacing(1)
                if player:
                    fit = position_fit(player, slot_id)
                    word, sem = _FIT_WORD.get(fit, ("", ""))
                    ovr = int(round(_player_overall(player)))
                    toi, actual = toi_display(player, slot_id)
                    _name = getattr(player, 'full_name', '?')
                    if compact:
                        _name = _name.split()[-1] if _name.split() else _name
                    btn = QPushButton(
                        f"{slot_short(slot_id)}  {_name}  ·  {ovr} OVR")
                    btn.setToolTip(f"{getattr(player, 'full_name', '?')} — "
                                   "click for profile")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.setMinimumWidth(0)
                    btn.setSizePolicy(QSizePolicy.Ignored,
                                      QSizePolicy.Preferred)
                    btn.setStyleSheet(
                        "text-align:left; font-weight:700; border:none;")
                    btn.clicked.connect(
                        lambda _c=False, _p=player: self._open_profile(_p))
                    fl.addWidget(btn)
                    meta = QLabel(
                        f"{word} · {'TOI' if actual else 'Proj. TOI'} {toi}")
                    style_text(meta, semantic(sem) if sem else "muted", 11, 700)
                    fl.addWidget(meta)
                else:
                    lab = QLabel(f"{slot_short(slot_id)}  — empty —")
                    style_text(lab, "faint", 12)
                    fl.addWidget(lab)
                return frame

            chem_notes = []
            def _unit_row(title, sids, situation="ev", chem_sids=None):
                players = [slot_map.get(sid) for sid in sids
                           if slot_map.get(sid) is not None]
                chem_players = [slot_map.get(sid) for sid in
                                (chem_sids if chem_sids is not None else sids)
                                if slot_map.get(sid) is not None]
                avg = (round(sum(_player_overall(p) for p in players)
                             / len(players)) if players else None)
                score, hook, why = chemistry(chem_players, situation, team)
                if score is not None:
                    chem_notes.append((title, score, hook, why))
                row = QHBoxLayout()
                row.setSpacing(4)
                unit = QFrame()
                unit.setStyleSheet(
                    f"QFrame {{ background:{tc['primary']}; "
                    "border-radius:4px; }")
                unit.setFixedWidth(168)
                ul = QVBoxLayout(unit)
                ul.setContentsMargins(9, 4, 9, 4)
                ul.setSpacing(1)
                t = QLabel(title)
                style_text(t, tc["on_primary"], 13, 900)
                ul.addWidget(t)
                meta = []
                if avg:
                    meta.append(f"OVR {avg}")
                if score is not None:
                    meta.append(f"Chem {score} ({chemistry_word(score)})")
                if meta:
                    m = QLabel(" · ".join(meta))
                    m.setWordWrap(True)
                    style_text(m, tc["on_primary"], 11)
                    ul.addWidget(m)
                row.addWidget(unit)
                for sid in sids:
                    row.addWidget(_cell(sid, slot_map.get(sid),
                                        compact=len(sids) >= 5), 1)
                lay.addLayout(row)

            filled = sum(1 for v in slot_map.values() if v is not None)
            if filled == 0:
                note = QLabel(
                    "<b>No lines set yet.</b> Click <b>Auto Best "
                    "(All Lines)</b> below to dress your best lineup "
                    "instantly, or open a line tab to pick players "
                    "slot by slot — then Save Lines.")
                note.setWordWrap(True)
                style_text(note, "warn2", 13)
                lay.addWidget(note)
            elif getattr(self, "_auto_populated", False):
                note = QLabel(
                    "Lines were auto-filled with your best available "
                    "players — tweak any tab, or just Save Lines and play.")
                note.setWordWrap(True)
                style_text(note, "muted", 12)
                lay.addWidget(note)

            _section("EVEN STRENGTH")
            for i in range(1, 5):
                _unit_row(f"Line {i}", [f"LW{i}", f"C{i}", f"RW{i}"])
            _section("DEFENSE PAIRINGS & GOALIES")
            for n in range(1, 4):
                _unit_row(f"Pair {n}",
                          [f"D{(n - 1) * 2 + 1}", f"D{(n - 1) * 2 + 2}"])
            _unit_row("Goalies", ["G1", "G2"], chem_sids=[])
            _section("SPECIAL TEAMS")
            for unit, sids, sit in [
                ("Power Play 1", ["PP1_LW", "PP1_C", "PP1_RW", "PP1_D1", "PP1_D2"], "pp"),
                ("Power Play 2", ["PP2_LW", "PP2_C", "PP2_RW", "PP2_D1", "PP2_D2"], "pp"),
                ("Penalty Kill 1", ["PK1_F1", "PK1_F2", "PK1_D1", "PK1_D2"], "pk"),
                ("Penalty Kill 2", ["PK2_F1", "PK2_F2", "PK2_D1", "PK2_D2"], "pk"),
            ]:
                _unit_row(unit, sids, situation=sit)

            # Footer: chemistry notes + scratches (words behind numbers)
            roster = list(getattr(team, "roster", None) or []) if team else []
            dressed_es = {str(getattr(slot_map.get(sid), "id", ""))
                          for sid in slot_map
                          if slot_map.get(sid) is not None and "_" not in sid}
            scratches = [p for p in roster
                         if str(getattr(p, "id", "")) not in dressed_es]
            scratches.sort(key=_player_overall, reverse=True)
            foot = QHBoxLayout()
            foot.setSpacing(4)
            notes_frame = QFrame(); notes_frame.setObjectName("tile")
            nl = QVBoxLayout(notes_frame)
            nl.setContentsMargins(9, 6, 9, 6)
            nt = QLabel("CHEMISTRY NOTES"); nt.setObjectName("tile-title")
            nl.addWidget(nt)
            if not chem_notes:
                _none = QLabel("No chemistry flags — every unit is "
                               "in the ordinary band.")
                _none.setWordWrap(True)
                style_text(_none, "muted", 11)
                nl.addWidget(_none)
            for title, sc, hook, why in chem_notes:
                lab = QLabel(f"<b>{title}</b> — chem {sc} "
                             f"({chemistry_word(sc)}, {hook}): {why}")
                lab.setWordWrap(True)
                style_text(lab, "muted", 11)
                nl.addWidget(lab)
            nl.addStretch()
            foot.addWidget(notes_frame, 3)
            scr_frame = QFrame(); scr_frame.setObjectName("tile")
            sl = QVBoxLayout(scr_frame)
            sl.setContentsMargins(9, 6, 9, 6)
            st = QLabel("NOT DRESSED (EVEN STRENGTH)")
            st.setObjectName("tile-title")
            sl.addWidget(st)
            if scratches:
                for p in scratches[:8]:
                    btn = QPushButton(
                        f"{getattr(p, 'full_name', '?')}  ·  "
                        f"{_pos_key(getattr(p, 'primary_position', '?')).upper()}"
                        f"  ·  {int(round(_player_overall(p)))} OVR")
                    btn.setCursor(Qt.PointingHandCursor)
                    btn.setStyleSheet("text-align:left; border:none;")
                    btn.clicked.connect(
                        lambda _c=False, _p=p: self._open_profile(_p))
                    sl.addWidget(btn)
            else:
                sl.addWidget(QLabel("Everyone is dressed."))
            sl.addStretch()
            foot.addWidget(scr_frame, 2)
            lay.addLayout(foot)

            legend = QLabel(
                "Click a name for his profile. Fit: ✓ Natural · "
                "! Playable · ✕ Out of position — colour plus words, "
                "never colour alone. Proj. TOI is typical deployment "
                "for the slot until actual ice time is recorded.")
            legend.setWordWrap(True)
            style_text(legend, "muted", 11)
            lay.addWidget(legend)
            lay.addStretch()
        except Exception as e:
            print(f"[lines] overview failed: {e}")

    def _get_player_name(self, player):
        """Get display name for a player object or None."""
        if not player:
            return "---"
        return getattr(player, 'full_name', getattr(player, 'name', '---'))
