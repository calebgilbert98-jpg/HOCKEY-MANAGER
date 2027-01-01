"""Lines editor: 9-tab layout per Caleb's v0.26.13 redesign.

Tabs: OVERVIEW | LINE 1-4 | GOALIES | PP1 | PP2 | PK1 | PK2
Each line tab shows forwards + D pairings; goalies have their own
tab (Chris) -- starter/backup are not a Line 1 afterthought.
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
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen

from .base import BaseScreen, clear_layout, left_click
from .fog_display import (CHEM_BANDS, archetype_label, chemistry,
                          chemistry_word,
                          slot_label,
                          slot_short, toi_display, unit_title)
from ..widgets.player_table import PlayerTable
from ..palette import semantic
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_pill, style_text

import logging

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Position fit (mirrors web FAM table; uses engine familiarity when available)
# ---------------------------------------------------------------------------

_POS_NAME_TO_KEY = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "DEFENSE": "D",
    "GOALIE": "G", "GOALTENDER": "G",
}


def _pos_key(pos):
    """Normalize a position to its string key (enum, value, or name)."""
    try:
        v = pos.value if hasattr(pos, "value") else str(pos)
    except Exception:
        v = str(pos)
    return _POS_NAME_TO_KEY.get(str(v).upper(), v)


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
    if s in ("LD", "RD"):
        # Generic D has no side; an LD on the right (or vice versa)
        # is off-side -- playable (fam 75), never "Natural".
        return p == "D"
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
        _log.debug("suppressed exception", exc_info=True)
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
    """'LW1' -> 'LW'; 'PP1_LW' -> 'LW'; 'D3' -> 'LD' (odd = left
    side of the pair, even = 'RD'); 'PP1_D1' -> 'LD', 'PP1_D2' ->
    'RD'; 'PK1_F1' -> 'F'; 'G1' -> 'G'. Collapsing D slots to a
    generic 'D' made every off-side defenceman read "Natural"."""
    import re
    s = str(slot_id or "")
    m = re.match(r"^D(\d+)$", s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = re.match(r"^[A-Z]+\d+_D(\d+)$", s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = re.match(r"^([A-Z]+)\d+$", s)
    if m:
        return m.group(1)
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


def gp_played(unit):
    return any(int(getattr(p, "games_played", 0) or 0) > 0 for p in unit)


_FIT_WORD = {"green": ("✓ Natural", "good"),
             "yellow": ("! Playable", "warn"),
             "red": ("✕ Out of position", "bad")}


def _initials(name):
    parts = [w for w in str(name or "").replace("-", " ").split() if w]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _jersey(player):
    try:
        n = int(getattr(player, "jersey_number", 0) or 0)
    except (TypeError, ValueError):
        n = 0
    return f"#{n}" if n > 0 else ""


def injury_label(player):
    """'IR'/'LTIR' when on injured reserve, 'INJ' when hurt, else ''.

    Mirrors the roster health badges so a dressed-but-hurt player is
    impossible to miss on his card (red marker, words not colour alone).
    """
    if player is None:
        return ""
    try:
        # Lane B's shared source (adds games-remaining); same words
        # on cards, overview and roster.
        from .lineup_source import injury_label as _shared
        return _shared(player)
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    try:
        import ir_system as _irs
        st = _irs.ir_status_of(player)
        if st and st != "None":
            return str(st).upper()
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    try:
        if bool(getattr(player, "is_injured", False)):
            return "INJ"
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    return ""


def _ovr_color(ovr):
    """OVR number colour by tier (palette-aware semantic hues)."""
    try:
        v = float(ovr)
    except (TypeError, ValueError):
        v = 0
    from native_ui.palette import rating_color
    return rating_color(v)


def _chem_color(score):
    if score is None:
        return TOKENS["faint"]
    # Ramp colours on the chemistry bands (no info-blue tier).
    if score >= CHEM_BANDS[0][0]:
        return semantic("gold")
    if score >= CHEM_BANDS[1][0]:
        return semantic("good")
    if score >= CHEM_BANDS[2][0]:
        return semantic("ok")
    return semantic("bad")


def _team_colors(game):
    team = getattr(game, "user_team", None)
    try:
        from native_ui.team_colors import colors
        return colors(getattr(team, "team_name", "") if team else "")
    except Exception:
        return {"primary": TOKENS["accent_dark"],
                "secondary": TOKENS["accent"],
                "on_primary": "#ffffff", "abbr": ""}


def _vivid_accent(tc):
    """Card top-edge colour: the club colour that actually shows on
    dark ice (Boston's secondary is black, Toronto's is white)."""
    def _score(hexv):
        try:
            c = QColor(hexv)
            return c.saturationF() * 0.6 + c.lightnessF() * 0.4
        except Exception:
            return 0.0
    cands = [tc.get(k) for k in ("secondary", "accent", "primary")
             if tc.get(k)]
    if not cands:
        return TOKENS["accent"]
    return max(cands, key=_score)


# Key attributes per position group for the card mini-bars (NHL 14's
# bottom info panel, folded onto the nameplate). Direct Player fields;
# a missing/zero attribute hides its bar instead of faking a value.
_CARD_ATTRS = {
    "F": (("SHT", "shooting"), ("PAS", "passing"),
          ("SKT", "skating"), ("DEF", "defensive_awareness")),
    "D": (("DEF", "defensive_awareness"), ("CHK", "checking"),
          ("PAS", "passing"), ("SKT", "skating")),
    "G": (("GOA", "goaltending"), ("REF", "reflexes"),
          ("POS", "positioning"), ("REB", "rebound_control")),
}


def _attr_value(player, field):
    try:
        v = float(getattr(player, field, 0) or 0)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    if v <= 1.5:  # 0-1 fraction scale on some generated players
        v *= 100.0
    return max(0.0, min(100.0, v))


def _bar_color(value):
    """Shared attribute ramp (palette.rating_color)."""
    from native_ui.palette import rating_color
    return rating_color(value)


class _AttrBar(QWidget):
    """One labelled attribute mini-bar (label · track · value)."""

    def __init__(self, label, value, parent=None):
        super().__init__(parent)
        self._value = value
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lab = QLabel(label)
        lab.setFixedWidth(30)
        style_text(lab, "muted2", 10, 800)
        lay.addWidget(lab)
        self._track = QWidget()
        self._track.setFixedHeight(7)
        self._track.setSizePolicy(QSizePolicy.Expanding,
                                  QSizePolicy.Fixed)
        self._track.setStyleSheet("background: transparent;")
        lay.addWidget(self._track, 1)
        num = QLabel(str(int(round(value))))
        num.setFixedWidth(24)
        num.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        style_text(num, _ovr_color(value), 11, 800)
        lay.addWidget(num)
        self.setToolTip(f"{label} {int(round(value))}")

    def paintEvent(self, event):
        super().paintEvent(event)
        r = self._track.geometry()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TOKENS["surface"]))
        p.drawRoundedRect(QRectF(r), 3.5, 3.5)
        fill = QRectF(r)
        # Player-card 40-100 fill scale, like AttributeBar.
        from native_ui.widgets.attribute_bar import rescale
        fill.setWidth(max(7.0, r.width() * rescale(self._value) / 100.0))
        p.setBrush(QColor(_bar_color(self._value)))
        p.drawRoundedRect(fill, 3.5, 3.5)
        p.end()


class _ChemBar(QWidget):
    """Chemistry 0-100 bar; ticks/tooltip from fog_display.CHEM_BANDS
    (the engine hook thresholds -- one band truth)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._score = None
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_score(self, score):
        self._score = score
        self.setToolTip("Chemistry bands: " + " · ".join(
            f"{word} {floor}+" if floor else f"{word} below "
            f"{CHEM_BANDS[-2][0]}"
            for floor, word, _h in reversed(CHEM_BANDS)))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 2, 0, -2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TOKENS["surface"]))
        p.drawRoundedRect(r, 4, 4)
        if self._score is not None:
            fill = QRectF(r)
            fill.setWidth(max(8.0, r.width()
                              * max(0, min(100, self._score)) / 100.0))
            p.setBrush(QColor(_chem_color(self._score)))
            p.drawRoundedRect(fill, 4, 4)
        p.setPen(QPen(QColor(TOKENS["bg"]), 1))
        for tick in (b[0] for b in CHEM_BANDS if b[0]):
            x = r.left() + r.width() * tick / 100.0
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.end()


class _RinkPanel(QFrame):
    """Faint night-ice rink behind the formation (menu-hero language,
    rotated: attack up, own crease at the bottom where the goalie
    card sits). Markings stay translucent so nameplates read first."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        grad = QLinearGradient(0, r.top(), 0, r.bottom())
        grad.setColorAt(0.0, QColor("#10264a"))
        grad.setColorAt(0.55, QColor("#0d1d3a"))
        grad.setColorAt(1.0, QColor("#0a1730"))
        p.setBrush(grad)
        p.setPen(QPen(QColor(TOKENS["border_strong"]), 1))
        p.drawRoundedRect(r, 14, 14)
        ice = r.adjusted(12, 12, -12, -12)
        p.save()
        p.setClipRect(ice)
        w, h = ice.width(), ice.height()
        cx = ice.center().x()

        def hline(frac, color, width):
            y = ice.top() + h * frac
            p.setPen(QPen(color, width))
            p.drawLine(QPointF(ice.left(), y), QPointF(ice.right(), y))

        hline(0.30, QColor(70, 130, 240, 150), 14)    # blue line
        hline(0.52, QColor(220, 60, 70, 90), 5)       # centre red
        hline(0.74, QColor(70, 130, 240, 150), 14)    # blue line
        hline(0.93, QColor(220, 60, 70, 90), 2)       # goal line

        def circle(x, y, rad, color, width=2):
            p.setPen(QPen(color, width))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), rad, rad)
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 3.5, 3.5)

        rad = min(w * 0.085, h * 0.11)
        circle(cx, ice.top() + h * 0.52, rad * 0.9,
               QColor(120, 170, 255, 110))
        for fx in (0.20, 0.80):
            for fy in (0.16, 0.86):
                circle(ice.left() + w * fx, ice.top() + h * fy, rad,
                       QColor(230, 90, 100, 120))
        # Own crease, bottom centre, under the goalie card.
        gy = ice.top() + h * 0.93
        p.setPen(QPen(QColor(120, 170, 255, 120), 2))
        p.setBrush(QColor(70, 130, 240, 45))
        p.drawChord(QRectF(cx - 34, gy - 34, 68, 68), 0, 180 * 16)
        # Skate scratches, deterministic and very faint.
        p.setPen(QPen(QColor(255, 255, 255, 12), 1))
        for i in range(30):
            x = ice.left() + (i * 197 % max(1, int(w)))
            y = ice.top() + (i * 89 % max(1, int(h)))
            p.drawLine(QPointF(x, y), QPointF(x + 42, y + (i % 5 - 2) * 4))
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(180, 205, 240, 70), 2))
        p.drawRoundedRect(ice, 30, 30)
        p.end()


class LineSlot(QFrame):
    """Player nameplate card at a rink position (click to pick).

    NHL 14 edit-lines feel: team-colour top edge, initials disc,
    sweater number, big tier-coloured OVR, fit as a worded pill (never
    a green wireframe box), red INJ/IR marker when hurt, TOI and key
    attribute mini-bars. Right-click a filled slot to clear/profile.
    """

    def __init__(self, slot_id, label, parent=None):
        super().__init__(parent)
        self.slot_id = slot_id
        self.player = None
        self._accent = TOKENS["accent"]
        self._primary = TOKENS["accent_dark"]
        self._on_primary = "#ffffff"
        self.on_hover = None  # (slot) -> bottom info strip update
        self.setObjectName("line-slot")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.setToolTip(f"{slot_label(slot_id)} — click to pick a player, "
                        "right-click to clear")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 9)
        layout.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._label = QLabel(self._card_title(slot_id, label))
        style_text(self._label, "muted2", 11, 800,
                   extra="letter-spacing:1px;")
        self._label.setMinimumWidth(0)
        self._label.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Preferred)
        top.addWidget(self._label)
        top.addStretch()
        self._inj = QLabel("")
        self._inj.setObjectName("inj-marker")
        style_pill(self._inj, semantic("bad"), size=11, weight=900,
                   bg=TOKENS["danger_bg"])
        self._inj.hide()
        top.addWidget(self._inj)
        self._fit_pill = QLabel("")
        self._fit_pill.hide()
        top.addWidget(self._fit_pill)
        layout.addLayout(top)

        mid = QHBoxLayout()
        mid.setSpacing(10)
        self._disc = QLabel("?")
        self._disc.setFixedSize(52, 52)
        self._disc.setAlignment(Qt.AlignCenter)
        mid.addWidget(self._disc)
        names = QVBoxLayout()
        names.setSpacing(1)
        self._name = QLabel("— empty —")
        style_text(self._name, "text_strong", 17, 800)
        self._name.setMinimumWidth(0)
        self._name.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
        self._sub = QLabel("Click to pick a player")
        style_text(self._sub, "muted", 12)
        self._sub.setMinimumWidth(0)
        self._sub.setSizePolicy(QSizePolicy.Ignored,
                                QSizePolicy.Preferred)
        names.addWidget(self._name)
        self._arch = QLabel("")
        self._arch.setObjectName("archetype-chip")
        self._arch.setMinimumWidth(0)
        self._arch.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
        names.addWidget(self._arch)
        names.addWidget(self._sub)
        mid.addLayout(names, 1)
        ovr_box = QVBoxLayout()
        ovr_box.setSpacing(0)
        self._ovr_big = QLabel("—")
        self._ovr_big.setAlignment(Qt.AlignRight)
        style_text(self._ovr_big, "faint", 26, 900)
        ovr_cap = QLabel("OVR")
        ovr_cap.setAlignment(Qt.AlignRight)
        style_text(ovr_cap, "muted2", 10, 800, extra="letter-spacing:2px;")
        ovr_box.addWidget(self._ovr_big)
        ovr_box.addWidget(ovr_cap)
        mid.addLayout(ovr_box)
        layout.addLayout(mid)

        self._meta = QLabel("")
        style_text(self._meta, "muted", 12, 700)
        self._meta.setMinimumWidth(0)
        self._meta.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
        layout.addWidget(self._meta)
        self._meta2 = QLabel("")
        style_text(self._meta2, "muted2", 12)
        self._meta2.setMinimumWidth(0)
        self._meta2.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Preferred)
        layout.addWidget(self._meta2)
        layout.addStretch()
        self._attrs_lay = QVBoxLayout()
        self._attrs_lay.setSpacing(3)
        layout.addLayout(self._attrs_lay)
        self._apply_card_style()

    @staticmethod
    def _card_title(slot_id, label):
        short = slot_short(slot_id)
        if short in ("Left D", "Right D"):
            return short.upper() + "EFENSE"  # LEFT/RIGHT DEFENSE
        if short in ("Starter", "Backup"):
            return f"{short.upper()} GOALIE"
        return f"{short.upper()} · {label.upper()}"

    # -- styling -------------------------------------------------------------
    def set_team_colors(self, tc):
        self._primary = tc.get("primary") or self._primary
        self._accent = _vivid_accent(tc)
        self._on_primary = tc.get("on_primary") or "#ffffff"
        self._apply_card_style()
        self._paint_disc()

    def _apply_card_style(self):
        if self.player is None:
            self.setStyleSheet(
                "QFrame#line-slot { background: rgba(13,19,32,150);"
                f" border: 1px dashed {TOKENS['border_strong']};"
                " border-radius: 10px; }"
                "QFrame#line-slot:hover {"
                f" border: 1px dashed {self._accent}; }}")
        else:
            self.setStyleSheet(
                "QFrame#line-slot { background: rgba(13,19,32,232);"
                f" border: 1px solid {TOKENS['border_strong']};"
                f" border-top: 3px solid {self._accent};"
                " border-radius: 10px; }"
                "QFrame#line-slot:hover {"
                f" border: 1px solid {self._accent};"
                f" border-top: 3px solid {self._accent}; }}")

    def _paint_disc(self):
        radius = self._disc.width() // 2
        if self.player is None:
            self._disc.setText("?")
            self._disc.setStyleSheet(
                f"background: {TOKENS['surface']};"
                f" color: {TOKENS['faint']}; border-radius: {radius}px;"
                " font-size: 20px; font-weight: 900;")
        else:
            self._disc.setText(
                _initials(getattr(self.player, "full_name", "?")))
            self._disc.setStyleSheet(
                f"background: {TOKENS['panel_alt']};"
                f" color: {self._primary};"
                f" border: 2px solid {self._accent};"
                f" border-radius: {radius}px;"
                " font-size: 19px; font-weight: 900;")

    # -- interaction -----------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Short windows: drop the attribute bars (and shrink the
        # disc) instead of squeezing labels into each other.
        compact = self.height() < 185
        if compact != getattr(self, "_compact", False):
            self._compact = compact
            for i in range(self._attrs_lay.count()):
                w = self._attrs_lay.itemAt(i).widget()
                if w is not None:
                    w.setVisible(not compact)
            size = 40 if compact else 52
            self._disc.setFixedSize(size, size)
            self._paint_disc()

    def enterEvent(self, event):
        super().enterEvent(event)
        if callable(self.on_hover):
            self.on_hover(self)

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
        clear_layout(self._attrs_lay)
        if player:
            name = getattr(player, "full_name", "?")
            self._name.setText(name)
            self._name.setToolTip(name)
            pos = _pos_key(getattr(player, "primary_position", None)
                           or getattr(player, "position", "?")).upper()
            ovr = int(round(_player_overall(player)))
            age = getattr(player, "age", "?")
            fit = position_fit(player, self.slot_id)
            word, sem = _FIT_WORD.get(fit, ("", ""))
            toi, actual = toi_display(player, self.slot_id)
            gp = int(getattr(player, "games_played", 0) or 0)
            pts = int(getattr(player, "points", 0) or 0)
            sub_bits = [b for b in (_jersey(player), pos,
                                    f"Age {age}") if b]
            self._sub.setText(" · ".join(sub_bits))
            _arch = archetype_label(player)
            self._arch.setText(f"◆ {_arch.upper()}")
            self._arch.setToolTip(f"Archetype: {_arch} — how he plays")
            style_text(self._arch, "gold", 13, 900,
                       extra=f"background:{TOKENS['panel_alt']};"
                             f"border:1px solid {TOKENS['gold']};"
                             "border-radius:4px; padding:2px 7px;")
            self._ovr_big.setText(str(ovr))
            style_text(self._ovr_big, _ovr_color(ovr), 26, 900)
            self._meta.setText(f"{ovr} OVR · {word}" if word
                               else f"{ovr} OVR")
            style_text(self._meta,
                       semantic(sem) if sem else "muted", 12, 700)
            toi_label = "TOI" if actual else "Proj. TOI"
            self._meta2.setText(
                f"{toi_label} {toi} · GP {gp} · {pts} pts")
            if word:
                self._fit_pill.setText(word)
                style_pill(self._fit_pill, semantic(sem), size=11,
                           weight=800)
                self._fit_pill.show()
            else:
                self._fit_pill.hide()
            inj = injury_label(player)
            if inj:
                self._inj.setText(f"✚ {inj}")
                self._inj.setToolTip(
                    f"{name} is injured ({inj}) — dressing him risks "
                    "re-injury; pick a healthy replacement or accept "
                    "the risk.")
                self._inj.show()
            else:
                self._inj.hide()
            for lab, field in _CARD_ATTRS[_pos_group(player)]:
                value = _attr_value(player, field)
                if value is not None:
                    self._attrs_lay.addWidget(_AttrBar(lab, value))
        else:
            self._name.setText("— empty —")
            self._arch.setText("")
            self._arch.setStyleSheet("")
            self._sub.setText("Click to pick a player")
            self._ovr_big.setText("—")
            style_text(self._ovr_big, "faint", 26, 900)
            self._meta.setText("")
            self._meta2.setText("")
            self._fit_pill.hide()
            self._inj.hide()
        self._paint_disc()
        self._apply_card_style()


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
                # Canonical Player.overall_rating() is int 1-99, but
                # fraction-scale players (fresh/save-state) can return
                # 0-1 here too; unscaled, a 93 dresses below an 82.
                return v * 100.0 if 0 < v <= 1.5 else v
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
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(pl)

    # Hard eligibility: injured/IR players are never auto-dressed,
    # even when that leaves a slot empty (empty is honest; dressing
    # an IR man on L1/PP1 was the lying state).
    from .lineup_source import dress_eligible as _eligible
    pool = [pl for pl in all_players if _eligible(pl)]
    skaters = sorted([pl for pl in pool if not _is_goalie(pl)],
                     key=_player_overall, reverse=True)
    goalies = sorted([pl for pl in pool if _is_goalie(pl)],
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
    for tab_ids in (("line1", "line2", "line3", "line4", "goalies"),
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
            # Hard-ineligible override: a saved/GM lineup dressing an
            # injured/IR player is scrubbed and refilled from healthy
            # roster players, never left dressed with just a label.
            # Same for a healthy waiver-wire player (in transit to
            # the AHL, cannot dress): injured_dressed only labels
            # injuries, so a wire man in a slot never triggered the
            # refill -- dress_eligible already excludes him, the
            # trigger just never asked.
            from .lineup_source import (injured_dressed as _bad,
                                        normalize_lineup as _norm,
                                        dress_eligible as _elig0)
            _dressed = list(_norm(lineup).values()) + [
                p for k, p in lineup.items()
                if p is not None and str(k).startswith(
                    ("PP1_", "PP2_", "PK1_", "PK2_"))]
            if not _bad(lineup) and all(_elig0(p) for p in _dressed):
                return False
            players = list(getattr(team, "roster", None) or [])
            fresh = build_auto_lineup(players)
            native = {k: v for k, v in lineup.items()
                      if k in fresh or k in ("G1", "G2")}
            for slot, player in fresh.items():
                native.setdefault(slot, player)
            from .lineup_source import dress_eligible as _eligible
            # Refill each ineligible slot from healthy roster players
            # not already dressed in that situation group (best
            # overall, natural position first) -- never duplicate a
            # man already dressed, never leave a hole a healthy
            # scratch could fill.
            def _group(slot):
                if slot.startswith(("PP1_", "PP2_")):
                    return "PP"
                if slot.startswith(("PK1_", "PK2_")):
                    return "PK"
                return "ES"
            for slot, player in list(native.items()):
                if player is None or _eligible(player):
                    continue
                used = {str(getattr(q, "id", id(q)))
                        for s2, q in native.items()
                        if q is not None and s2 != slot
                        and _group(s2) == _group(slot)
                        and _eligible(q)}
                want = _slot_pos(slot)
                cands = [q for q in players if _eligible(q)
                         and str(getattr(q, "id", id(q))) not in used]
                cands.sort(key=lambda q: (
                    _natural_fit(_pos_key(
                        getattr(q, "primary_position", None)
                        or getattr(q, "position", "")).upper(), want),
                    _player_overall(q)), reverse=True)
                native[slot] = cands[0] if cands else None
            merged = dict(native)
            merged.update(LinesScreen._to_sim_format(native))
            team.lineup = merged
            return True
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
                  ("D1", "Defense"), ("D2", "Defense")],
        "goalies": [("G1", "Starter"), ("G2", "Backup")],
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

    # Left unit list (NHL 14 edit-lines menu): every unit one click
    # away, current unit lit in team colours.
    _NAV = (("overview", "Overview"), ("line1", "Line 1"),
            ("line2", "Line 2"), ("line3", "Line 3"),
            ("line4", "Line 4"), ("goalies", "Goalies"),
            ("pp1", "Power Play 1"),
            ("pp2", "Power Play 2"), ("pk1", "Penalty Kill 1"),
            ("pk2", "Penalty Kill 2"))

    def __init__(self, tab_id, title, game, parent=None):
        super().__init__(parent)
        self.tab_id = tab_id
        self.game = game
        self._slots = {}
        self._on_change = None  # callback set by LinesScreen
        self._roster_provider = None   # () -> roster players
        self._dressed_provider = None  # () -> ids dressed in this group
        self._open_profile = None      # (player) -> profile
        self._unit_nav = None          # (tab_id) -> switch unit tab
        self._hover_slot_id = None
        self._tc_key = None
        tc = _team_colors(game)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(10, 8, 10, 8)

        # Team-colour header band: unit name in club colours, fit
        # legend as worded pills (never colour alone).
        self._header = QFrame()
        self._header.setObjectName("lines-header")
        head_lay = QHBoxLayout(self._header)
        head_lay.setContentsMargins(14, 7, 14, 7)
        head_lay.setSpacing(10)
        self._header_title = QLabel(unit_title(tab_id).upper())
        head_lay.addWidget(self._header_title)
        self._header_team = QLabel("")
        head_lay.addWidget(self._header_team)
        # Coach-upgrade threshold, surfaced: the scrub that re-dresses
        # a clear scratch (93 OVR goalie behind an 82 starter) only
        # fires at this OVR gap, and never on GM-held lines.
        try:
            from roster_limits import COACH_UPGRADE_OVR_GAP as _gap
        except Exception:
            _gap = 2
        self._coach_upgrade_lbl = QLabel(
            f"Coach upgrade: scratch draws in at +{_gap} OVR")
        self._coach_upgrade_lbl.setToolTip(
            "Coach-held lines only (GM lines are law): a healthy "
            f"scratch -- goalie or skater -- replaces the worst "
            f"dressed player in his group when he out-rates him by "
            f"at least {_gap} OVR. The better dressed goalie is G1 "
            f"at the same +{_gap} gap.")
        style_text(self._coach_upgrade_lbl, "muted2", 11)
        head_lay.addWidget(self._coach_upgrade_lbl)
        head_lay.addStretch()
        self._legend_lbls = []
        for sem, text in (("good", "✓ Natural"), ("warn", "! Playable"),
                          ("bad", "✕ Out of position")):
            lbl = QLabel(text)
            style_pill(lbl, semantic(sem), size=11, weight=800,
                       bg="rgba(10,14,23,140)")
            head_lay.addWidget(lbl)
            self._legend_lbls.append(lbl)
        layout.addWidget(self._header)

        body = QHBoxLayout()
        body.setSpacing(8)

        # Left: unit list.
        nav = QFrame()
        nav.setObjectName("tile")
        nav.setFixedWidth(168)
        nav_lay = QVBoxLayout(nav)
        nav_lay.setContentsMargins(8, 8, 8, 8)
        nav_lay.setSpacing(4)
        nav_title = QLabel("UNITS")
        nav_title.setObjectName("tile-title")
        nav_lay.addWidget(nav_title)
        self._nav_btns = {}
        for nav_id, nav_label in self._NAV:
            btn = QPushButton(nav_label)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setCheckable(True)
            btn.setChecked(nav_id == tab_id)
            btn.clicked.connect(
                lambda _c=False, _id=nav_id: self._nav_to(_id))
            nav_lay.addWidget(btn)
            self._nav_btns[nav_id] = btn
        nav_lay.addStretch()
        hint = QLabel("Click a nameplate to pick · right-click to "
                      "clear / profile · hover for his line below.")
        hint.setWordWrap(True)
        style_text(hint, "faint", 11)
        nav_lay.addWidget(hint)
        body.addWidget(nav)

        # Centre: rink formation over the chemistry/info strip.
        centre = QVBoxLayout()
        centre.setSpacing(8)
        rink = _RinkPanel()
        grid = QGridLayout(rink)
        grid.setContentsMargins(26, 20, 26, 20)
        grid.setSpacing(12)
        for col in range(6):
            grid.setColumnStretch(col, 1)
        placed_rows = set()
        for slot_id, label in self.SLOTS.get(tab_id, []):
            slot = LineSlot(slot_id, label)
            slot.set_team_colors(tc)
            slot.mousePressEvent = left_click(
                lambda s=slot: self._on_slot_click(s))
            slot.on_hover = self._on_slot_hover
            row, col, span = self._rink_cell(slot_id)
            grid.addWidget(slot, row, col, 1, span)
            placed_rows.add(row)
            self._slots[slot_id] = slot
        # Ghost rows where this tab owns no slots, so the formation
        # keeps its shape (and says where those players are set).
        if tab_id == "goalies":
            # Slim signposts, not two giant empty panels squeezing the
            # goalie cards to the bottom (footage): rows 0/1 stay
            # short, the goalie row takes the rink.
            for r, txt in ((0, "FORWARD LINES — set on the Line 1–4 tabs"),
                           (1, "DEFENSE PAIRINGS — set on the Line 1–3 tabs")):
                g = self._ghost(txt, "line1")
                g.setFixedHeight(42)
                grid.addWidget(g, r, 1, 1, 4)
            placed_rows.update((0, 1))
        if 1 not in placed_rows:
            grid.addWidget(self._ghost(
                "DEFENSE PAIRINGS — set on the Line 1–3 tabs", "line3"),
                1, 1, 1, 4)
            placed_rows.add(1)
        if 2 not in placed_rows and self._situation() == "ev":
            grid.addWidget(self._ghost(
                "GOALIES — set on the Goalies tab", "goalies"), 2, 2, 1, 2)
            placed_rows.add(2)
        for row in range(3):
            if tab_id == "goalies":
                grid.setRowStretch(row, 1 if row == 2 else 0)
            else:
                grid.setRowStretch(row, 1 if row in placed_rows else 0)
        centre.addWidget(rink, 1)

        # Bottom strip: unit OVR + chemistry bar + why + hovered
        # player's line. (Replaces the old duplicated text list of
        # the same five names already on the cards.)
        self._summary_frame = QFrame()
        self._summary_frame.setObjectName("tile")
        self._summary_lay = QVBoxLayout(self._summary_frame)
        self._summary_lay.setContentsMargins(12, 7, 12, 7)
        self._summary_lay.setSpacing(4)
        centre.addWidget(self._summary_frame)
        body.addLayout(centre, 1)

        # Right: not-dressed rail, full height.
        self._scratch_frame = QFrame()
        self._scratch_frame.setObjectName("tile")
        self._scratch_frame.setFixedWidth(254)
        self._scratch_lay = QVBoxLayout(self._scratch_frame)
        self._scratch_lay.setContentsMargins(10, 8, 10, 8)
        self._scratch_lay.setSpacing(4)
        body.addWidget(self._scratch_frame)

        layout.addLayout(body, 1)
        self._apply_team_colors(tc)

    @staticmethod
    def _rink_cell(slot_id):
        """(row, col, span) on the 6-column formation grid:
        LW-C-RW over LD-RD over goalie (PK forwards pinch in)."""
        import re
        s = str(slot_id)
        if s == "G1":
            return (2, 2, 2)
        if s == "G2":
            return (2, 4, 2)
        m = re.match(r"^(?:PP\d_|PK\d_)?(LW|C|RW|D\d+|F\d+)\d*$", s)
        pos = m.group(1) if m else ""
        if pos == "LW":
            return (0, 0, 2)
        if pos == "C":
            return (0, 2, 2)
        if pos == "RW":
            return (0, 4, 2)
        if pos.startswith("F"):
            return (0, 1, 2) if pos == "F1" else (0, 3, 2)
        if pos.startswith("D"):
            return (1, 1, 2) if int(pos[1:]) % 2 else (1, 3, 2)
        return (0, 2, 2)

    def _ghost(self, text, target_tab):
        btn = QPushButton(text)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        btn.setStyleSheet(
            "QPushButton { background: rgba(13,19,32,110);"
            f" color: {TOKENS['muted2']};"
            f" border: 1px dashed {TOKENS['border_strong']};"
            " border-radius: 10px; font-size: 12px; font-weight: 700;"
            " letter-spacing: 1px; }"
            f"QPushButton:hover {{ color: {TOKENS['text']}; }}")
        btn.clicked.connect(lambda _c=False: self._nav_to(target_tab))
        return btn

    def _nav_to(self, tab_id):
        if tab_id == self.tab_id:
            return
        if callable(self._unit_nav):
            self._unit_nav(tab_id)
        # Keep this tab's list honest if navigation is unavailable.
        for nav_id, btn in self._nav_btns.items():
            btn.setChecked(nav_id == self.tab_id)

    def _apply_team_colors(self, tc=None):
        tc = tc or _team_colors(self.game)
        key = (tc.get("primary"), tc.get("secondary"))
        if key == self._tc_key:
            return
        self._tc_key = key
        team = getattr(self.game, "user_team", None)
        team_name = getattr(team, "team_name", "") if team else ""
        self._header.setStyleSheet(
            "QFrame#lines-header {"
            f" background: {TOKENS['panel']};"
            f" border: 1px solid {TOKENS['border']};"
            f" border-bottom: 2px solid {tc['primary']};"
            " border-radius: 8px; }")
        style_text(self._header_title, "text_strong", 19, 900,
                   extra="letter-spacing:2px;")
        abbr = tc.get("abbr") or ""
        self._header_team.setText(
            f"{abbr} · {team_name}".strip(" ·") if team_name else abbr)
        style_text(self._header_team, tc["primary"], 12, 700)
        for nav_id, btn in self._nav_btns.items():
            if nav_id == self.tab_id:
                btn.setStyleSheet(
                    "QPushButton { text-align:left; padding:7px 10px;"
                    f" background:{TOKENS['surface']};"
                    f" color:{TOKENS['text_strong']};"
                    f" border-left:4px solid {tc['primary']};"
                    " border-radius:5px; font-weight:800; }")
            else:
                btn.setStyleSheet(
                    "QPushButton { text-align:left; padding:7px 10px;"
                    f" background:{TOKENS['panel_alt']};"
                    f" color:{TOKENS['muted']}; border:none;"
                    " border-radius:5px; font-weight:700; }"
                    "QPushButton:hover {"
                    f" color:{TOKENS['text']};"
                    f" background:{TOKENS['surface']}; }}")
        for slot in self._slots.values():
            slot.set_team_colors(tc)

    def _on_slot_hover(self, slot):
        self._hover_slot_id = slot.slot_id
        lbl = getattr(self, "_info_lbl", None)
        if lbl is not None:
            lbl.setText(self._player_info_text(slot))

    def _player_info_text(self, slot):
        p = slot.player if slot is not None else None
        if p is None:
            return (f"{slot_label(slot.slot_id)} is empty — click the "
                    "nameplate to pick a player.")
        pos = _pos_key(getattr(p, "primary_position", None)
                       or getattr(p, "position", "?")).upper()
        ovr = int(round(_player_overall(p)))
        toi, actual = toi_display(p, slot.slot_id)
        fit = position_fit(p, slot.slot_id)
        word = _FIT_WORD.get(fit, ("", ""))[0]
        bits = [b for b in (_jersey(p),
                            getattr(p, "full_name", "?")) if b]
        text = " ".join(bits)
        text += (f" · {pos} · {ovr} OVR · Age {getattr(p, 'age', '?')}"
                 f" · GP {int(getattr(p, 'games_played', 0) or 0)}"
                 f" · {int(getattr(p, 'goals', 0) or 0)}G"
                 f" {int(getattr(p, 'assists', 0) or 0)}A"
                 f" {int(getattr(p, 'points', 0) or 0)}P"
                 f" · {'TOI' if actual else 'Proj. TOI'} {toi}")
        if word:
            text += f" · {word}"
        inj = injury_label(p)
        if inj:
            text += f" · ✚ {inj} — injured, dressed at risk"
        return text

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
        self._apply_team_colors()
        clear_layout(self._summary_lay)
        clear_layout(self._scratch_lay)
        unit = self._unit_players()
        team = getattr(self.game, "user_team", None)
        if self.tab_id == "goalies":
            # No chemistry fiction for a tandem: name the starter/
            # backup read honestly (starter carries the net).
            bits = []
            for sid, lab in (("G1", "Starter"), ("G2", "Backup")):
                p = self._slots[sid].player
                if p is None:
                    bits.append(f"{lab} — empty")
                else:
                    toi, actual = toi_display(p, sid)
                    bits.append(
                        f"{lab} <b>{getattr(p, 'full_name', '?')}</b> "
                        f"{int(round(_player_overall(p)))} OVR · "
                        f"{'TOI' if actual else 'Proj. TOI'} {toi}")
            head = QLabel("GOALIES — UNIT READ · " + " · ".join(bits))
            head.setWordWrap(True)
            style_text(head, "text", 13)
            self._summary_lay.addWidget(head)
            note = QLabel(
                "The starter gets the net; the backup dresses and "
                "waits. Swap them here — G1/G2 save exactly as shown.")
            note.setWordWrap(True)
            style_text(note, "muted", 12)
            self._summary_lay.addWidget(note)
        elif unit:
            score, hook, why = chemistry(unit, self._situation(), team)
            avg = round(sum(_player_overall(p) for p in unit) / len(unit))
            toi_bits = []
            for sid, slot in self._slots.items():
                if slot.player is not None and sid not in ("G1", "G2"):
                    toi, _actual = toi_display(slot.player, sid)
                    toi_bits.append(toi)
            chem = (f"Chemistry <b>{score}</b> ({chemistry_word(score)}, "
                    f"{hook})" if score is not None else "Chemistry —")
            hurt = sum(1 for s in self._slots.values()
                       if s.player is not None and injury_label(s.player))
            head = QLabel(
                f"{unit_title(self.tab_id).upper()} — UNIT READ · "
                f"Unit OVR <b>{avg}</b> · {chem} · "
                f"{'TOI' if toi_bits and gp_played(unit) else 'Proj. TOI'} "
                f"{' / '.join(toi_bits)}"
                + (f" · <b>✚ {hurt} injured dressed</b>" if hurt else ""))
            head.setWordWrap(True)
            style_text(head, "text", 13)
            self._summary_lay.addWidget(head)
            bar = _ChemBar()
            bar.set_score(score)
            self._summary_lay.addWidget(bar)
            why_lbl = QLabel(why)
            why_lbl.setWordWrap(True)
            style_text(why_lbl, "muted", 12)
            self._summary_lay.addWidget(why_lbl)
        else:
            head = QLabel(
                f"{unit_title(self.tab_id).upper()} — UNIT READ · "
                "Chemistry — · no players dressed in this unit yet; "
                "click a nameplate or use Auto Best.")
            head.setWordWrap(True)
            self._summary_lay.addWidget(head)
            bar = _ChemBar()
            bar.set_score(None)
            self._summary_lay.addWidget(bar)
        hover_slot = self._slots.get(self._hover_slot_id or "")
        self._info_lbl = QLabel(
            self._player_info_text(hover_slot) if hover_slot is not None
            else "Hover a nameplate for his line · click to change · "
                 "right-click to clear / profile.")
        self._info_lbl.setWordWrap(True)
        style_text(self._info_lbl, "text_soft", 12, 700)
        self._summary_lay.addWidget(self._info_lbl)

        # Not-dressed rail: every scratch in this situation, best
        # first, INJ marker included; click opens his profile.
        stitle = QLabel("NOT DRESSED IN THIS SITUATION")
        stitle.setObjectName("tile-title")
        stitle.setWordWrap(True)
        self._scratch_lay.addWidget(stitle)
        roster = []
        if self._roster_provider is not None:
            roster = list(self._roster_provider() or [])
        if self._dressed_provider is not None:
            dressed = set(self._dressed_provider() or set())
        else:
            dressed = {str(getattr(s.player, "id", ""))
                       for s in self._slots.values() if s.player}
        want_g = self.tab_id == "goalies"
        scratches = [p for p in roster
                     if str(getattr(p, "id", "")) not in dressed
                     and (_pos_group(p) == "G") == want_g]
        scratches.sort(key=_player_overall, reverse=True)
        if scratches:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet(
                "QScrollArea { border:none; background:transparent; }")
            host = QWidget()
            host_lay = QVBoxLayout(host)
            host_lay.setContentsMargins(0, 0, 4, 0)
            host_lay.setSpacing(4)
            for p in scratches:
                host_lay.addWidget(self._scratch_row(p))
            host_lay.addStretch()
            scroll.setWidget(host)
            self._scratch_lay.addWidget(scroll, 1)
            count = QLabel(f"{len(scratches)} not dressed here — "
                           "click a name for his profile.")
            count.setWordWrap(True)
            style_text(count, "faint", 11)
            self._scratch_lay.addWidget(count)
        else:
            none = QLabel("Everyone on the roster is dressed here.")
            none.setWordWrap(True)
            style_text(none, "muted", 12)
            self._scratch_lay.addWidget(none)
            self._scratch_lay.addStretch()

    def _scratch_row(self, p):
        row = QFrame()
        row.setObjectName("scratch-row")
        row.setCursor(Qt.PointingHandCursor)
        row.setStyleSheet(
            "QFrame#scratch-row {"
            f" background:{TOKENS['panel_alt']};"
            f" border:1px solid {TOKENS['border']};"
            " border-radius:7px; }"
            "QFrame#scratch-row:hover {"
            f" border:1px solid {TOKENS['accent']}; }}")
        row.mousePressEvent = left_click(
            lambda _p=p: self._open_profile and self._open_profile(_p))
        lay = QHBoxLayout(row)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(8)
        disc = QLabel(_initials(getattr(p, "full_name", "?")))
        disc.setFixedSize(30, 30)
        disc.setAlignment(Qt.AlignCenter)
        tc = _team_colors(self.game)
        disc.setStyleSheet(
            f"background:{TOKENS['panel_alt']}; color:{tc['primary']};"
            f" border:1px solid {tc['primary']};"
            " border-radius:15px; font-size:11px; font-weight:900;")
        lay.addWidget(disc)
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel(getattr(p, "full_name", "?"))
        style_text(name, "text", 12, 700)
        name.setMinimumWidth(0)
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip(getattr(p, "full_name", "?"))
        pos = _pos_key(getattr(p, "primary_position", None)
                       or getattr(p, "position", "?")).upper()
        meta_bits = [b for b in (_jersey(p), pos) if b]
        meta = QLabel(" · ".join(meta_bits))
        style_text(meta, "muted2", 11)
        names.addWidget(name)
        names.addWidget(meta)
        lay.addLayout(names, 1)
        inj = injury_label(p)
        if inj:
            pill = QLabel(f"✚ {inj}")
            pill.setObjectName("inj-marker")
            style_pill(pill, semantic("bad"), size=10, weight=900,
                       bg=TOKENS["danger_bg"])
            lay.addWidget(pill)
        ovr = int(round(_player_overall(p)))
        ovr_lbl = QLabel(str(ovr))
        style_text(ovr_lbl, _ovr_color(ovr), 16, 900)
        lay.addWidget(ovr_lbl)
        return row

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
        ("goalies", "GOALIES"),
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
        "goalies": ("goalies",),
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
            tab._unit_nav = self._nav_to_unit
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

    def _nav_to_unit(self, tab_id):
        """Left unit list on a unit tab -> switch tabs (NHL 14 menu)."""
        for idx, (tid, _title) in enumerate(self.TAB_ORDER):
            if tid == tab_id:
                self.tabs.setCurrentIndex(idx)
                return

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
            _log.debug("suppressed exception", exc_info=True)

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
            from .lineup_source import dress_eligible as _eligible
            all_players = [p for p in (getattr(team, "roster", None)
                                       or []) if _eligible(p)] if team else []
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
            "! playable, ✕ out of position. Injured / IR players "
            "cannot be dressed and are not listed.")
        style_text(hint, "muted", 12)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        def _pick(player):
            # One player, one slot per situation group: a player may skate
            # on an ES line and a PP unit (or PP and PK), but never twice
            # in the same group. Re-picking the player already in this slot
            # is a no-op, not a duplicate.
            if player is not None:
                from .lineup_source import dress_eligible as _eligible
                if not _eligible(player):
                    modal.warning(
                        dlg, "Lines",
                        f"{getattr(player, 'full_name', '?')} is injured "
                        f"or on injured reserve and cannot be dressed. "
                        f"Activate him from IR first.")
                    return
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
            from .lineup_source import injured_dressed as _bad
            bad = _bad(full_map)
            if bad:
                details = "; ".join(
                    f"{getattr(pl, 'full_name', '?')} ({label}) at "
                    f"{', '.join(slots)}" for pl, slots, label in bad)
                modal.warning(
                    self, "Lines",
                    f"Cannot save: injured/IR players cannot be "
                    f"dressed — {details}. Replace them or activate "
                    f"them from IR first.")
                return
            # Multiplayer client: the host owns the lineup. Send it and
            # leave the local copy alone; the next sync shows what the
            # host stored. (A local write here vanished on that sync.)
            try:
                routed = self._mp_route(
                    "set_lines", {"lines": self._mp_lines_payload(full_map)})
            except Exception as e:
                modal.warning(self, "Lines",
                              f"Couldn't reach the host ({e}). Nothing "
                              "changed -- try again.")
                return
            if routed:
                modal.information(
                    self, "Lines",
                    "Lines sent to the host. They show here after the "
                    "next sync.")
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
    def _mp_lines_payload(slot_map):
        """The host's set_lines shape (GameManager._mp_set_lines), as
        player ids: Forwards 4 x [LW, C, RW], Defense 3 x [L, R],
        Goalies [G1, G2], and PP1/PP2/PK1/PK2 as {Forwards, Defense}."""
        def pid(key):
            p = slot_map.get(key)
            return None if p is None else str(getattr(p, "id", ""))

        def listed(keys):
            return [x for x in (pid(k) for k in keys) if x]

        payload = {
            "Forwards": [[pid(f"{pos}{i}") for pos in ("LW", "C", "RW")]
                         for i in range(1, 5)],
            "Defense": [[pid(f"D{2 * i - 1}"), pid(f"D{2 * i}")]
                        for i in range(1, 4)],
            "Goalies": [pid("G1"), pid("G2")],
        }
        for unit in ("PP1", "PP2"):
            payload[unit] = {
                "Forwards": listed(f"{unit}_{pos}" for pos in ("LW", "C", "RW")),
                "Defense": listed((f"{unit}_D1", f"{unit}_D2"))}
        for unit in ("PK1", "PK2"):
            payload[unit] = {
                "Forwards": listed((f"{unit}_F1", f"{unit}_F2")),
                "Defense": listed((f"{unit}_D1", f"{unit}_D2"))}
        return payload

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
            # League-wide, not user-only: AI clubs left the fantasy
            # draft with empty lineups (only the user club was ever
            # auto-populated). Idempotent; GM lines stay law.
            try:
                from roster_limits import ensure_all_teams_lines
                ensure_all_teams_lines(
                    getattr(getattr(self.game, "league", None),
                            "teams", None) or [user_team],
                    user_team=user_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self._auto_populated = auto_populate_team_lines(user_team)
            # Stored lineup may predate the roster (fantasy draft /
            # trade): scrub invalid slots and coach-upgrade clear
            # scratches (e.g. 93 OVR goalie behind an 82 starter) so
            # the dressed display matches who the sim will dress.
            # GM-held lines are untouched inside the scrub.
            try:
                from roster_limits import scrub_team_lineup
                scrub_team_lineup(user_team, injured_fill=False)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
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
                        _log.debug("suppressed exception", exc_info=True)
            self._take_snapshot()
            for tab in self._line_tabs.values():
                tab.refresh_summary()
            # Update overview tab
            self._render_overview()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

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
                    from .lineup_source import injury_label as _inj_lbl
                    _inj = _inj_lbl(player)
                    # INJ/OVR live once, in the meta line below —
                    # repeating them here read as two markers.
                    btn = QPushButton(
                        f"{slot_short(slot_id)}  {_jersey(player)} "
                        f"{_name}")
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
                        f"<span style='color:{TOKENS['accent_light']};"
                        f"font-weight:900'>◆ "
                        f"{archetype_label(player).upper()}</span><br>"
                        f"<span style='color:{_ovr_color(ovr)};"
                        f"font-weight:800'>{ovr} OVR</span> · "
                        f"<span style='color:"
                        f"{semantic(sem) if sem else TOKENS['muted']}'>"
                        f"{word}</span> · "
                        f"{'TOI' if actual else 'Proj. TOI'} {toi}"
                        + (f" · <span style='color:{semantic('bad')};"
                           # compact PP/PK cells clip the full
                           # "IR · 5 games" — short label there,
                           # full text in the banner/cards.
                           f"font-weight:900'>✚ "
                           f"{_inj.split(' ·')[0] if compact else _inj}"
                           "</span>" if _inj else ""))
                    style_text(meta, "muted", 11, 700)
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
                    f"QFrame {{ background:{TOKENS['panel_alt']};"
                    f" border-left:4px solid {tc['primary']}; "
                    "border-radius:4px; }")
                unit.setFixedWidth(168)
                ul = QVBoxLayout(unit)
                ul.setContentsMargins(9, 4, 9, 4)
                ul.setSpacing(1)
                t = QLabel(title)
                style_text(t, "text_strong", 13, 900)
                ul.addWidget(t)
                meta = []
                if avg:
                    meta.append(f"OVR {avg}")
                if score is not None:
                    meta.append(f"Chem {score} ({chemistry_word(score)})")
                if meta:
                    m = QLabel(" · ".join(meta))
                    m.setWordWrap(True)
                    style_text(m, "muted", 11)
                    ul.addWidget(m)
                if score is not None:
                    bar = _ChemBar()
                    bar.setFixedHeight(8)
                    bar.set_score(score)
                    ul.addWidget(bar)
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

            from .lineup_source import injured_dressed as _inj_dressed
            _hurt = _inj_dressed(slot_map)
            if _hurt:
                _names = ", ".join(
                    f"{getattr(p, 'full_name', '?')} ({lbl})"
                    for p, _slots, lbl in _hurt)
                warn = QLabel(
                    f"⚠ <b>Injured player{'s' if len(_hurt) > 1 else ''} "
                    f"dressed:</b> {_names} — replace "
                    f"{'them' if len(_hurt) > 1 else 'him'} before "
                    f"the next game or he plays hurt.")
                warn.setWordWrap(True)
                style_text(warn, "danger_light", 13, 700)
                lay.addWidget(warn)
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
