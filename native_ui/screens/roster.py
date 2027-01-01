"""Roster screen: 5 tabs (NHL / AHL / Prospects / Depth Chart / Salary Cap).

Native port of web_ui roster (templates/roster.html + screens/roster.py +
static/js/roster.js). Calls the game object directly -- no Flask/HTTP.
"""
import hashlib
import os
import re

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QLineEdit, QButtonGroup, QTableWidgetItem, QMenu, QMessageBox,
    QInputDialog, QFrame, QGridLayout, QScrollArea, QTableWidget,
    QProgressBar, QHeaderView, QSizePolicy, QLayout, QStyledItemDelegate, QStyle,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QSettings, QSize, QRectF, QPoint
from PySide6.QtGui import (QBrush, QFont, QIcon, QLinearGradient, QPainter,
                           QPen, QPixmap)
from native_ui.skin import QColor, paint_badge

from .base import BaseScreen, FlowLayout, clear_layout, tier_label
from .fog_display import (archetype_label, morale_tip, morale_word,
                          pot_band, slot_label)
from ..widgets.player_table import PlayerTable
from native_ui.wording import sentence
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# helpers (ported from web_ui roster.js / screens/roster.py)
# ---------------------------------------------------------------------------

_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G",
    "C": "C", "LW": "LW", "RW": "RW", "LD": "LD", "RD": "RD", "G": "G",
}

_SLOT_RE = re.compile(r"^([A-Z]+?)(\d*)$")


def _clean_position(pos):
    try:
        s = str(pos or "")
        if "." in s:
            s = s.split(".")[-1]
        s = s.strip().upper()
        return _POSITION_ABBR.get(s, s or "?")
    except Exception:
        return "?"


def _pos_group(pos_abbr):
    """F / D / G grouping used by the Pos pill filter."""
    p = (pos_abbr or "").upper()
    if p == "G":
        return "G"
    if p in ("D", "LD", "RD"):
        return "D"
    return "F"


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v < 0:
        return "-" + _fmt_money(-v)
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _player_ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = fn()
            if v:
                return int(v)
        v = getattr(p, "overall", None)
        if v:
            return int(v)
    except Exception:
        pass
    return 0


def _health_badges(p):
    badges = []
    try:
        import ir_system as _irs
        st = _irs.ir_status_of(p)
        if st and st != "None":
            badges.append(st)
    except Exception:
        pass
    if safe_call(lambda: bool(getattr(p, "is_injured", False)), False, context="roster/get_is_injured"):
        if "IR" not in badges and "LTIR" not in badges:
            badges.append("INJ")
    try:
        import roster_limits as _rl
        if _rl.is_emergency_filler(p):
            badges.append("EMERGENCY")
    except Exception:
        pass
    return badges


def _morale_label(v):
    if v >= 80:
        return "Elated"
    if v >= 60:
        return "Happy"
    if v >= 40:
        return "Content"
    if v >= 20:
        return "Unhappy"
    return "Angry"


def _player_salary(p):
    """Per-player cap hit: contract salary first (matches finances screen),
    then direct .salary. The direct Player.salary attr is legacy/unset."""
    c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
    if c is not None:
        hit = safe_call(lambda: int(getattr(c, "salary", 0) or 0), 0, context="roster/get_contract_salary")
        if hit:
            return hit
    return safe_call(lambda: int(getattr(p, "salary", 0) or 0), 0, context="roster/get_player_salary") or 0


def _contract_years(p):
    c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
    if c is None:
        return 0
    return safe_call(lambda: int(getattr(c, "years_remaining", 0) or 0), 0, context="roster/get_contract_years")


def change_jersey(screen, gm, team, player):
    """Ask for a new number and set it, or send it to the multiplayer
    host. True when the number changed here."""
    from immortality import jersey_number_ok
    from mp_routes import _mp_route
    current = int(getattr(player, "jersey_number", 0) or 0)
    number, ok = modal.get_int(
        screen, "Jersey Number",
        f"Number for {player.full_name} (current #{current}).\n"
        f"Retired numbers stay retired; goalie numbers stay with "
        f"goalies; duplicates blocked.",
        current, 1, 98)
    if not ok or number == current:
        return False
    ok, reason = jersey_number_ok(team, player, number)
    if not ok:
        modal.warning(screen, "Jersey Number", reason)
        return False
    if _mp_route(gm, "set_jersey", {"player_id": str(player.id),
                                    "number": number}):
        return False
    player.jersey_number = number
    return True


def _unit_label(slot_prefix, idx):
    n = idx if idx else 1
    if slot_prefix in ("LW", "C", "RW"):
        return ("forwards", f"Line {n}", n)
    if slot_prefix in ("LD", "RD"):
        return ("defense", f"Pairing {n}", n)
    if slot_prefix in ("G", "GK"):
        return ("goalies", "Goalies", 0)
    return ("other", "Other", 99)


def synced_lineup(team):
    """The one lineup Depth Chart and ROLE may read: the stored,
    synced lineup -- never a regenerated best-lines guess.

    Materializes nested from flat/native keys via scrub (which ends
    in flatten_lineup, the single sync point) when nested is absent;
    an existing lineup is scrubbed only (GM lines stay law, coach
    upgrade on coach-held), a truly empty lineup is auto-populated
    once, and a GM-cleared lineup stays empty. Depth previously
    regenerated best_lines() whenever nested was absent, so it
    dressed different players than Lines/ROLE on the same save
    (Boston footage 2026-12-29: Depth Carter/Fisher vs Lines/ROLE
    injured Steiner/Campbell)."""
    if team is None:
        return {}
    try:
        from roster_limits import ensure_team_lines_populated
        ensure_team_lines_populated(team, injured_fill=False)
    except Exception:
        pass
    lineup = safe_call(lambda: getattr(team, "lineup", None), None,
                       context="roster/synced_lineup") or {}
    if isinstance(lineup, dict) and lineup:
        try:
            from quick_sim import flatten_lineup
            flatten_lineup(lineup)
        except Exception:
            pass
    return lineup if isinstance(lineup, dict) else {}


def _group_lineup(lineup):
    """Ordered Depth units read from nested only (the synced source).

    Slot ids are the native editor ids LinesScreen shows, so
    Depth == Lines slot for slot by construction."""
    if not isinstance(lineup, dict):
        return []
    units = []

    def _row(rows, i):
        try:
            row = rows[i] if i < len(rows) else None
        except Exception:
            row = None
        return row if isinstance(row, (list, tuple)) else []

    def _at(row, j):
        return row[j] if j < len(row) else None

    forwards = lineup.get("Forwards") or []
    for i in range(4):
        row = _row(forwards, i)
        units.append({"group": "forwards", "label": f"Line {i + 1}",
                      "slots": [{"slot": f"{k}{i + 1}",
                                 "player": _at(row, j)}
                                for j, k in enumerate(("LW", "C", "RW"))]})
    defense = lineup.get("Defense") or []
    for i in range(3):
        row = _row(defense, i)
        units.append({"group": "defense", "label": f"Pairing {i + 1}",
                      "slots": [{"slot": f"D{2 * i + 1}",
                                 "player": _at(row, 0)},
                                {"slot": f"D{2 * i + 2}",
                                 "player": _at(row, 1)}]})
    goalies = lineup.get("Goalies") or []
    units.append({"group": "goalies", "label": "Goalies",
                  "slots": [{"slot": f"G{i + 1}",
                             "player": _at(goalies, i)}
                            for i in range(2)]})
    if not any(s["player"] is not None
               for u in units for s in u["slots"]):
        return []
    return units



# --- roster soul: pills, avatars, form, last-season stats ------------------
# Position pill hues: hue encodes the position group at a glance
# (centres blue, wings green/violet, defence amber, goalies rose).
_POS_PILL = {
    "C": ("#164e7e", "#bfe3ff"), "LW": ("#14532d", "#bbf7d0"),
    "RW": ("#4c1d95", "#ddd6fe"), "LD": ("#713f12", "#fde68a"),
    "RD": ("#7c2d12", "#fed7aa"), "D": ("#713f12", "#fde68a"),
    "G": ("#831843", "#fbcfe8"),
}
_GROUP_DEFS = (("F", "FORWARDS"), ("D", "DEFENCE"), ("G", "GOALIES"))


def _ovr_pill(ovr):
    """(bg, fg) OVR pill -- the shared ramp, same as base.ovr_pill:
    gold 85+, green 75-84, white 60-74, red <60. No light-blue tier
    (the old 75-79 #bfdbfe / 85-89 green copy disagreed with every
    other screen about what an 87 looks like)."""
    from .base import ovr_pill
    return ovr_pill(ovr)


def _initials(name):
    parts = [w for w in re.split(r"\s+", str(name or "?")) if w]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


def _last_season_line(p):
    """Last season's stat line or None. Sources, freshest first:
    p.last_season (season_review stash), p.prior_season_stats
    (database_generator seed), latest season_history stints summed."""
    ls = getattr(p, "last_season", None)
    if isinstance(ls, dict) and int(ls.get("gp", 0) or 0) > 0:
        return {"gp": int(ls["gp"]), "g": int(ls.get("g", 0) or 0),
                "a": int(ls.get("a", 0) or 0),
                "pm": ls.get("plus_minus"), "w": int(ls.get("w", 0) or 0),
                "l": int(ls.get("l", 0) or 0),
                "sv_pct": float(ls.get("sv_pct", 0) or 0)}
    prior = getattr(p, "prior_season_stats", None)
    if prior is not None and int(getattr(prior, "games_played", 0) or 0) > 0:
        return {"gp": int(prior.games_played),
                "g": int(getattr(prior, "goals", 0) or 0),
                "a": int(getattr(prior, "assists", 0) or 0),
                "pm": int(getattr(prior, "plus_minus", 0) or 0),
                "w": int(getattr(prior, "wins", 0) or 0),
                "l": int(getattr(prior, "losses", 0) or 0),
                "sv_pct": float(getattr(prior, "save_percentage", 0) or 0)}
    hist = [s for s in (getattr(p, "season_history", None) or [])
            if isinstance(s, dict) and int(s.get("gp", 0) or 0) > 0]
    if hist:
        season = max(s.get("season") or 0 for s in hist)
        stints = [s for s in hist if (s.get("season") or 0) == season]
        sv = sum(int(s.get("sv", 0) or 0) for s in stints)
        sa = sum(int(s.get("sa", 0) or 0) for s in stints)
        pm = [s["plus_minus"] for s in stints if s.get("plus_minus") is not None]
        return {"gp": sum(int(s.get("gp", 0) or 0) for s in stints),
                "g": sum(int(s.get("g", 0) or 0) for s in stints),
                "a": sum(int(s.get("a", 0) or 0) for s in stints),
                "pm": sum(pm) if pm else None,
                "w": sum(int(s.get("w", 0) or 0) for s in stints),
                "l": sum(int(s.get("l", 0) or 0) for s in stints),
                "sv_pct": (sv / sa) if sa else 0.0}
    return None


def _display_stats(p):
    """(line, is_last_season). Preseason (0 GP) shows last season
    instead of a wall of zeros; the LS header label says so."""
    gp = int(getattr(p, "games_played", 0) or 0)
    if gp > 0:
        g = int(getattr(p, "goals", 0) or 0)
        a = int(getattr(p, "assists", 0) or 0)
        return ({"gp": gp, "g": g, "a": a,
                 "pm": int(getattr(p, "plus_minus", 0) or 0),
                 "w": int(getattr(p, "wins", 0) or 0),
                 "l": int(getattr(p, "losses", 0) or 0),
                 "sv_pct": float(getattr(p, "save_percentage", 0) or 0)},
                False)
    ls = _last_season_line(p)
    if ls:
        return ls, True
    return {"gp": 0, "g": 0, "a": 0, "pm": None, "w": 0, "l": 0,
            "sv_pct": 0.0}, False


def _form(p):
    """(text, sort_key, colour, tip) -- form (PD-14): simple
    average of his last 5 game ratings out of 10 ("7.2 \u2605"),
    via form_rating, the one definition user and AI share. The
    tooltip lists each game rating in the average. No hidden
    mesh_form fallback. Preseason keeps the labelled last-season
    seed (LS, same as base.form_text). Sort key stays on the old
    0-100 scale (avg x10) so ordering vs LS seeds is unchanged."""
    from form_rating import form_average, form_band, form_explanation
    avg = form_average(p)
    if avg is not None:
        band = form_band(avg)
        colour = (TOKENS["good_light"] if band == "hot"
                  else TOKENS["danger_light"] if band == "cold"
                  else TOKENS["muted"])
        return f"{avg:.1f} \u2605", avg * 10.0, colour, \
            form_explanation(p)
    ls = _last_season_line(p)
    if ls:
        if _clean_position(getattr(p, "primary_position", "")) == "G":
            txt = f"LS {ls['w']}W" if ls["w"] else f"LS {ls['gp']}GP"
            return txt, 50.0 + ls["w"], TOKENS["muted"], \
                "Form: last season (no games yet this season)"
        pts = ls["g"] + ls["a"]
        return f"LS {pts}", 50.0 + pts / 10.0, TOKENS["muted"], \
            "Form: last season points (no games yet this season)"
    return "—", 50.0, TOKENS["faint"], \
        "Form appears once games are played"


_ICON_CACHE = {}


def _status_icon(kind, colour):
    """Small painted icon: morale face / health cross / warning."""
    key = (kind, colour)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    pm = QPixmap(18, 18)
    pm.fill(Qt.transparent)
    pt = QPainter(pm)
    pt.setRenderHint(QPainter.Antialiasing)
    c = QColor(colour)
    if kind == "health_ok":
        pt.setPen(QPen(c, 3, Qt.SolidLine, Qt.RoundCap))
        pt.drawLine(9, 3, 9, 15)
        pt.drawLine(3, 9, 15, 9)
    elif kind == "health_bad":
        pt.setBrush(QBrush(c))
        pt.setPen(Qt.NoPen)
        pt.drawPolygon([QPoint(9, 2),
                        QPoint(16, 15),
                        QPoint(2, 15)])
        pt.setPen(QPen(QColor("#1a1205"), 2, Qt.SolidLine, Qt.RoundCap))
        pt.drawLine(9, 7, 9, 11)
        pt.drawPoint(9, 13)
    else:  # morale face, mouth by kind suffix
        pt.setBrush(QBrush(c))
        pt.setPen(Qt.NoPen)
        pt.drawEllipse(2, 2, 14, 14)
        pt.setBrush(QBrush(QColor("#101623")))
        pt.drawEllipse(6, 6, 2, 2)
        pt.drawEllipse(11, 6, 2, 2)
        pt.setPen(QPen(QColor("#101623"), 1.6, Qt.SolidLine, Qt.RoundCap))
        if kind == "morale_up":
            pt.drawArc(QRectF(5, 7, 8, 7), 200 * 16, 140 * 16)
        elif kind == "morale_down":
            pt.drawArc(QRectF(5, 10, 8, 7), 20 * 16, 140 * 16)
        else:
            pt.drawLine(6, 12, 12, 12)
    pt.end()
    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


_PORTRAIT_FILES = None
_AVATAR_CACHE = {}


def _avatar_icon(p, team_colours=None):
    """Face thumb from assets/web_portraits (same md5 pick as the
    player profile) when available, else an initials disc in the
    team/position colour. Cached; 28px."""
    name = str(getattr(p, "full_name", "?") or "?")
    pid = str(getattr(p, "id", "") or name)
    bg = (team_colours or {}).get("primary") or _POS_PILL.get(
        _clean_position(getattr(p, "primary_position", "")),
        ("#263449", ""))[0]
    key = (pid, bg)
    if key in _AVATAR_CACHE:
        return _AVATAR_CACHE[key]
    pm = QPixmap(28, 28)
    pm.fill(Qt.transparent)
    face = None
    global _PORTRAIT_FILES
    try:
        root = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))
        d = os.path.join(root, "assets", "web_portraits")
        if _PORTRAIT_FILES is None:
            _PORTRAIT_FILES = sorted(
                f for f in os.listdir(d)
                if f.lower().endswith((".webp", ".png", ".jpg", ".jpeg")))
        if _PORTRAIT_FILES:
            h = hashlib.md5(pid.encode("utf-8")).hexdigest()
            src = QPixmap(os.path.join(
                d, _PORTRAIT_FILES[int(h, 16) % len(_PORTRAIT_FILES)]))
            if not src.isNull():
                side = min(src.width(), src.height())
                face = src.copy((src.width() - side) // 2, 0, side, side) \
                    .scaled(28, 28, Qt.KeepAspectRatio,
                            Qt.SmoothTransformation)
    except Exception:
        face = None
    pt = QPainter(pm)
    pt.setRenderHint(QPainter.Antialiasing)
    if face is not None and not face.isNull():
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        path.addEllipse(QRectF(1, 1, 26, 26))
        pt.setClipPath(path)
        pt.drawPixmap(0, 0, face)
        pt.setClipping(False)
        pt.setPen(QPen(QColor(bg), 2))
        pt.setBrush(Qt.NoBrush)
        pt.drawEllipse(QRectF(1, 1, 26, 26))
    else:
        pt.setBrush(QBrush(QColor(bg)))
        pt.setPen(Qt.NoPen)
        pt.drawEllipse(QRectF(1, 1, 26, 26))
        fg = (team_colours or {}).get("on_primary") or "#ffffff"
        pt.setPen(QColor(fg))
        f = QFont()
        f.setBold(True)
        f.setPixelSize(11)
        pt.setFont(f)
        pt.drawText(pm.rect(), Qt.AlignCenter, _initials(name))
    pt.end()
    icon = QIcon(pm)
    if len(_AVATAR_CACHE) < 512:
        _AVATAR_CACHE[key] = icon
    return icon


class _PillDelegate(QStyledItemDelegate):
    """Rounded pill for jersey / position / OVR cells. Colours ride
    on the item (UserRole+2 bg, +3 fg) so sorting keeps them."""

    def _words(self, index):
        """A playing style is something to read, not a badge."""
        columns = getattr(self.parent(), "COLUMNS", ())
        at = index.column()
        return at < len(columns) and columns[at][0] == "archetype"

    def paint(self, painter, option, index):
        bg = index.data(Qt.UserRole + 2)
        if not bg:
            super().paint(painter, option, index)
            return
        painter.save()
        # Row background / selection first, text via the pill.
        opt = option
        style = opt.widget.style() if opt.widget else None
        if style is not None:
            style.drawPrimitive(QStyle.PE_PanelItemViewItem, opt,
                                painter, opt.widget)
        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        painter.setRenderHint(QPainter.Antialiasing)
        text = str(index.data() or "")
        paint_badge(painter, rect, text, bg,
                    index.data(Qt.UserRole + 3) or "#ffffff", option.font,
                    neutral=text in _POS_PILL or self._words(index))
        painter.restore()


# ---------------------------------------------------------------------------
# sortable item (numeric UserRole wins over display text)
# ---------------------------------------------------------------------------

class _SortItem(QTableWidgetItem):
    def __lt__(self, other):
        a = self.data(Qt.UserRole)
        b = other.data(Qt.UserRole)
        if a is not None and b is not None:
            try:
                return float(a) < float(b)
            except (TypeError, ValueError):
                pass
        return self.text() < other.text()


_COLUMN_NAMES = {
    "jersey": "Number", "pos": "Position", "archetype": "Playing style",
    "age": "Age", "ovr": "Overall", "tier": "Level", "pot": "Potential",
    "role": "Line", "salary": "Cap hit", "yrs": "Years left",
    "gp": "Games", "goals": "Goals (wins)", "assists": "Assists (losses)",
    "pts": "Points (save %)", "plusminus": "Plus/minus", "form": "Form",
    "morale": "Morale", "health": "Health"}


class RosterTable(PlayerTable):
    """Grouped roster table: FORWARDS / DEFENCE / GOALIES sections.

    Columns: # | PLAYER | POS | AGE | OVR | TIER | POT | ROLE |
    CAP HIT | YRS | GP | G | A | PTS | +/- | FORM | MORALE | HEALTH.
    Preseason stat columns show last season, labelled LS in the
    header. PLAYER is fixed sane (~250px); extra width is spread
    over ROLE/POT/MORALE/HEALTH, never dumped into PLAYER, and row
    height grows to fill the viewport (no black void under 23 rows).
    Sorting reorders within each group; headers stay put. Single-
    click name opens profile; # edits jersey; right-click menu.
    """

    COLUMNS = [
        ("jersey", "#", 44), ("name", "PLAYER", 218),
        ("pos", "POS", 50), ("archetype", "ARCHETYPE", 158),
        ("age", "AGE", 42), ("ovr", "OVR", 52),
        ("tier", "TIER", 96), ("pot", "POT", 96), ("role", "ROLE", 128),
        ("salary", "CAP HIT", 92), ("yrs", "YRS", 42), ("gp", "GP", 62),
        ("goals", "G/W", 62), ("assists", "A/L", 62),
        ("pts", "PTS/SV%", 84),
        ("plusminus", "+/-", 50), ("form", "FORM", 72),
        ("morale", "MORALE", 112), ("health", "HEALTH", 112),
    ]
    # key -> (min, max) when fitting columns to the viewport
    _FLEX = {"name": (188, 238), "archetype": (138, 190),
             "role": (96, 190), "pot": (84, 118),
             "morale": (92, 134), "health": (92, 134),
             "salary": (80, 120), "tier": (92, 108), "form": (64, 100),
             "gp": (44, 80), "goals": (44, 80), "assists": (44, 80),
             "age": (42, 64), "yrs": (42, 64),
             "jersey": (40, 52), "pos": (48, 62), "ovr": (48, 62)}
    _LS_KEYS = ("gp", "goals", "assists", "pts", "plusminus")
    # Nineteen columns cut each other off. These wait in the Columns menu.
    _SPARE = ("jersey", "tier", "plusminus", "morale")
    _FIXED = ("name",)

    @staticmethod
    def _stored():
        return QSettings("Puck Dynasty", "Roster")

    def hidden_keys(self):
        raw = self._stored().value("hidden_columns", None)
        keys = {k for k, _l, _w in self.COLUMNS} - set(self._FIXED)
        return set(self._SPARE) if raw is None else {
            k for k in str(raw).split(",") if k in keys}

    def apply_columns(self):
        hidden = self.hidden_keys()
        for c, (key, _l, _w) in enumerate(self.COLUMNS):
            self.setColumnHidden(c, key in hidden)
        self._fit_columns()

    def set_column(self, key, shown):
        hidden = self.hidden_keys()
        (hidden.discard if shown else hidden.add)(key)
        self._stored().setValue("hidden_columns", ",".join(sorted(hidden)))
        self.apply_columns()

    def columns_menu(self, parent):
        """Tick the columns you want; every roster table follows."""
        from PySide6.QtWidgets import QMenu
        menu, hidden = QMenu(parent), self.hidden_keys()
        for key, label, _w in self.COLUMNS:
            if key in self._FIXED:
                continue
            act = menu.addAction(_COLUMN_NAMES.get(key, label))
            act.setCheckable(True)
            act.setChecked(key not in hidden)
            act.toggled.connect(
                lambda on, k=key: self.set_column(k, on))
        return menu

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.role_map = {}
        self.team = None  # perceiving (user) club for POT belief
        self.team_colours = None
        self._morale_unvaried = False
        self.stats_ls = False
        self._sort_col = -1
        self._sort_order = Qt.AscendingOrder
        self._density_fitted = True  # base._fit_tables: hands off PLAYER
        self.setItemDelegate(_PillDelegate(self))
        self.setIconSize(QSize(28, 28))
        self.setSortingEnabled(False)  # grouped sort, see sortByColumn
        header = self.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        for c, (_k, _l, w) in enumerate(self.COLUMNS):
            header.setSectionResizeMode(c, QHeaderView.Interactive)
            self.setColumnWidth(c, w)
        header.setStretchLastSection(False)
        header.sectionClicked.connect(self._header_clicked)
        self.verticalHeader().setDefaultSectionSize(30)
        self.setShowGrid(False)
        self.apply_columns()

    # -- grouping / sorting -------------------------------------------------

    def _group_of(self, p):
        return _pos_group(_clean_position(
            getattr(p, "primary_position", "")))

    def _sort_key(self, p, col):
        key = self.COLUMNS[col][0]
        stats, _ls = _display_stats(p)
        if key == "name":
            return str(getattr(p, "full_name", "")).lower()
        if key == "pos":
            return _clean_position(getattr(p, "primary_position", ""))
        if key == "archetype":
            return archetype_label(p)
        if key in ("ovr", "tier"):
            return _player_ovr(p)
        if key == "pot":
            return pot_band(p, team=self.team)[1]
        if key == "role":
            return self.role_map.get(str(getattr(p, "id", "")), "")
        if key == "salary":
            return _player_salary(p)
        if key == "yrs":
            return _contract_years(p)
        if key == "gp":
            return stats["gp"]
        if key == "goals":
            return stats["w"] if self._group_of(p) == "G" else stats["g"]
        if key == "assists":
            return stats["l"] if self._group_of(p) == "G" else stats["a"]
        if key == "pts":
            return stats["sv_pct"] if self._group_of(p) == "G" \
                else stats["g"] + stats["a"]
        if key == "plusminus":
            return stats["pm"] if stats["pm"] is not None else -999
        if key == "form":
            return _form(p)[1]
        if key == "morale":
            return int(getattr(p, "morale", 0) or 0)
        if key == "health":
            return 1 if not _health_badges(p) else 0
        if key == "age":
            return int(getattr(p, "age", 0) or 0)
        return int(getattr(p, "jersey_number", 0) or 0)

    def sortByColumn(self, col, order):
        self._sort_col, self._sort_order = col, order
        self.horizontalHeader().setSortIndicator(col, order)
        if self._players:
            self.set_players(self._players)

    def _header_clicked(self, col):
        if col == self._sort_col:
            order = Qt.DescendingOrder \
                if self._sort_order == Qt.AscendingOrder \
                else Qt.AscendingOrder
        else:  # text ascending, numbers best-first
            order = Qt.AscendingOrder if self.COLUMNS[col][0] in (
                "name", "pos", "archetype", "role", "morale", "health") \
                else Qt.DescendingOrder
        self.sortByColumn(col, order)

    def set_players(self, players):
        players = list(players or [])
        self._players = players
        vals = {int(getattr(p, "morale", 0) or 0) for p in players}
        self._morale_unvaried = len(vals) <= 2 and (
            not vals or max(vals) - min(vals) <= 5)
        # LS mode: nobody has played yet but last-season lines exist.
        self.stats_ls = bool(players) and all(
            int(getattr(p, "games_played", 0) or 0) == 0 for p in players) \
            and any(_last_season_line(p) for p in players)
        self._update_headers()
        groups = {g: [p for p in players if self._group_of(p) == g]
                  for g, _ in _GROUP_DEFS}
        if self._sort_col >= 0:
            for g in groups:
                groups[g].sort(
                    key=lambda p: self._sort_key(p, self._sort_col),
                    reverse=self._sort_order == Qt.DescendingOrder)
        rows = []
        for g, label in _GROUP_DEFS:
            if groups[g]:
                rows.append((label, groups[g]))
        self.setRowCount(sum(1 + len(ps) for _l, ps in rows))
        r = 0
        for label, ps in rows:
            self._set_group_row(r, label, ps)
            r += 1
            for p in ps:
                self._set_row(r, p)
                r += 1
        self._fit_columns()
        self._fit_rows()

    def _update_headers(self):
        for c, (key, label, _w) in enumerate(self.COLUMNS):
            text = f"{label} LS" if self.stats_ls and key in self._LS_KEYS \
                else label
            item = self.horizontalHeaderItem(c)
            if item is None:
                self.setHorizontalHeaderItem(c, QTableWidgetItem(text))
            else:
                item.setText(text)
            if key in self._LS_KEYS:
                self.horizontalHeaderItem(c).setToolTip(
                    "Last season — no games played yet this season"
                    if self.stats_ls else "This season")

    def _set_group_row(self, row, label, ps):
        avg = round(sum(_player_ovr(p) for p in ps) / len(ps)) if ps else 0
        best = max(ps, key=_player_ovr) if ps else None
        text = f"{sentence(label)}  ·  {len(ps)}  ·  avg {avg} OVR"
        if best is not None:
            text += f"  ·  best {getattr(best, 'full_name', '?')} " \
                    f"{_player_ovr(best)}"
        item = QTableWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(12)
        item.setFont(f)
        tc = self.team_colours or {}
        item.setBackground(QColor(TOKENS["panel_alt"]))
        item.setForeground(QColor(TOKENS["text"]))
        self.setItem(row, 0, item)
        for c in range(1, len(self.COLUMNS)):
            blank = QTableWidgetItem("")
            blank.setFlags(Qt.NoItemFlags)
            blank.setBackground(
                QColor(TOKENS["panel_alt"]))
            self.setItem(row, c, blank)
        self.setSpan(row, 0, 1, len(self.COLUMNS))
        self.setRowHeight(row, 24)

    # -- fit width / height ---------------------------------------------------

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()
        self._fit_rows()

    def _fit_columns(self):
        vw = self.viewport().width()
        if vw < 400:
            return
        gone = {c for c in range(len(self.COLUMNS))
                if self.isColumnHidden(c)}
        widths = [0 if c in gone else w
                  for c, (_k, _l, w) in enumerate(self.COLUMNS)]
        delta = vw - sum(widths)
        # Spread surplus over flexible columns (capped); shrink the
        # same set (floored) on narrow windows instead of scrolling
        # PLAYER into a void or HEALTH into a field.
        for _ in range(4):
            if abs(delta) < 2:
                break
            flex = [(i, self._FLEX[k]) for i, (k, _l, _w)
                    in enumerate(self.COLUMNS)
                    if k in self._FLEX and i not in gone]
            room = [(i, (mx - widths[i]) if delta > 0
                     else (widths[i] - mn)) for i, (mn, mx) in flex]
            total_room = sum(max(0, r) for _i, r in room)
            if total_room <= 0:
                break
            for i, r in room:
                if r <= 0:
                    continue
                share = int(round(delta * r / total_room))
                share = max(-r, min(r, share)) if delta > 0 else \
                    -min(r, abs(share))
                widths[i] += share
            delta = vw - sum(widths)
        for c, w in enumerate(widths):
            if c not in gone and abs(self.columnWidth(c) - w) > 1:
                self.setColumnWidth(c, w)

    def _fit_rows(self):
        n = self.rowCount()
        if not n:
            return
        avail = self.viewport().height()
        if avail < 120:
            return
        group_rows = sum(1 for r in range(n) if self.row_player(r) is None)
        player_rows = n - group_rows
        if player_rows <= 0:
            return
        # Grow rows to fill the viewport; floor keeps big AHL/
        # prospect lists dense and scrolling instead of squashed.
        h = int((avail - group_rows * 24) / player_rows)
        h = max(25, min(34, h))
        for r in range(n):
            want = 24 if self.row_player(r) is None else h
            if self.rowHeight(r) != want:
                self.setRowHeight(r, want)

    # -- rows -----------------------------------------------------------------

    def _set_row(self, row, p):
        c = safe_call(lambda: getattr(p, "contract", None),
                      context="roster/get_contract")
        ovr = _player_ovr(p)
        sal = _player_salary(p)
        morale100 = safe_call(lambda: int(getattr(p, "morale", 0) or 0), 0,
                              context="roster/get_morale")
        pot_text, pot_sort, pot_tip = pot_band(p, team=self.team)
        cap = str(getattr(p, "captaincy", "") or "").strip()
        name = safe_call(lambda: getattr(p, "full_name", "?"), "?",
                         context="roster/get_full_name")
        if cap in ("C", "A"):
            name = f"{name}  ({cap})"
        pos = _clean_position(safe_call(
            lambda: getattr(p, "primary_position", ""), "",
            context="roster/get_primary_position"))
        goalie = pos == "G"
        stats, is_ls = _display_stats(p)
        gp, g, a = stats["gp"], stats["g"], stats["a"]
        pts = g + a
        pm = stats["pm"]
        health = ", ".join(_health_badges(p)) or "Healthy"
        form_text, form_sort, form_colour, form_tip = _form(p)
        if goalie:  # G/A/PTS carry W/L/SV% for goalies (tooltipped)
            g_txt, a_txt = str(stats["w"]), str(stats["l"])
            pts_txt = f"{stats['sv_pct']:.3f}".lstrip("0") \
                if stats["sv_pct"] else "—"
        else:
            g_txt, a_txt, pts_txt = str(g), str(a), str(pts)
        vals = {
            "jersey": f"#{safe_call(lambda: getattr(p, 'jersey_number', ''), '', context='roster/get_jersey_number')}",
            "name": name, "pos": pos,
            # "Offensive Defenseman" was cut off; the POS column says D.
            "archetype": archetype_label(p).replace(" Defenseman", " D"),
            "age": str(safe_call(lambda: getattr(p, "age", "?"), "?",
                                 context="roster/get_age")),
            "ovr": str(ovr), "tier": tier_label(ovr, p), "pot": pot_text,
            "role": self.role_map.get(str(getattr(p, "id", "")), "—"),
            "salary": _fmt_money(sal),
            "yrs": str(_contract_years(p)) if c is not None else "--",
            "gp": str(gp), "goals": g_txt, "assists": a_txt,
            "pts": pts_txt,
            "plusminus": "—" if goalie or pm is None else f"{pm:+d}",
            "form": form_text,
            "morale": morale_word(morale100), "health": health,
        }
        numeric = {
            "jersey": safe_call(lambda: int(getattr(p, "jersey_number", 0) or 0), 0, context="roster/get_jersey_number"),
            "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="roster/get_age"),
            "ovr": ovr, "pot": pot_sort, "salary": sal,
            "yrs": _contract_years(p), "gp": gp,
            "goals": stats["w"] if goalie else g,
            "assists": stats["l"] if goalie else a,
            "pts": stats["sv_pct"] if goalie else pts,
            "plusminus": pm if pm is not None else 0,
            "form": form_sort, "morale": morale100,
        }
        tc = self.team_colours or {}
        ls_tip = "Last season" if is_ls else "This season"
        for col, (key, _, _) in enumerate(self.COLUMNS):
            item = _SortItem(vals[key])
            if key in numeric:
                item.setData(Qt.UserRole, numeric[key])
            if key == "name":
                item.setData(Qt.UserRole + 1, p)
                item.setIcon(_avatar_icon(p, self.team_colours))
                item.setToolTip("Click to open profile")
                f = QFont(); f.setBold(True); item.setFont(f)
            elif key == "jersey":
                item.setData(Qt.UserRole + 2, TOKENS["panel_alt"])
                item.setData(Qt.UserRole + 3,
                             tc.get("primary") or TOKENS["text"])
                item.setToolTip("Click to change jersey number")
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "pos":
                bg, fg = _POS_PILL.get(pos, ("#263449", TOKENS["text_soft"]))
                item.setData(Qt.UserRole + 2, bg)
                item.setData(Qt.UserRole + 3, fg)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "archetype":
                # Caleb: archetype must read at a glance, not hide in
                # profile. Bold accent chip, neutral fill (colour-fix).
                from .base import ARCHETYPE_PILL
                item.setData(Qt.UserRole + 2, ARCHETYPE_PILL[0])
                item.setData(Qt.UserRole + 3, ARCHETYPE_PILL[1])
                item.setToolTip(f"Archetype: {vals[key]} — how he plays")
                f = QFont(); f.setBold(True); f.setPixelSize(13)
                item.setFont(f)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "ovr":
                bg, fg = _ovr_pill(ovr)
                item.setData(Qt.UserRole + 2, bg)
                item.setData(Qt.UserRole + 3, fg)
                item.setToolTip(f"{ovr} OVR · {tier_label(ovr, p)}")
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "pot":
                item.setToolTip(pot_tip)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "form":
                item.setForeground(QColor(form_colour))
                item.setToolTip(form_tip)
                f = QFont(); f.setBold(True); item.setFont(f)
                item.setTextAlignment(Qt.AlignCenter)
            elif key == "morale":
                kind = ("morale_up" if morale100 >= 60 else
                        "morale_down" if morale100 < 40 else "morale_flat")
                colour = (TOKENS["good"] if morale100 >= 60 else
                          TOKENS["danger"] if morale100 < 40
                          else TOKENS["warn"])
                item.setIcon(_status_icon(kind, colour))
                item.setToolTip(morale_tip(morale100,
                                           self._morale_unvaried))
                if morale100 >= 80:
                    item.setForeground(QColor(TOKENS["good_light"]))
                elif morale100 < 40:
                    item.setForeground(QColor(TOKENS["danger_light"]))
            elif key == "health":
                ok = health == "Healthy"
                item.setIcon(_status_icon(
                    "health_ok" if ok else "health_bad",
                    TOKENS["good"] if ok else TOKENS["danger_light"]))
                item.setForeground(QColor(
                    TOKENS["muted"] if ok else TOKENS["danger_light"]))
                item.setToolTip("Fit to play" if ok else health)
                if not ok:
                    f = QFont(); f.setBold(True); item.setFont(f)
            elif key in ("gp", "goals", "assists", "pts", "plusminus"):
                item.setTextAlignment(Qt.AlignCenter)
                if goalie and key in ("goals", "assists", "pts"):
                    item.setToolTip(
                        {"goals": "Wins", "assists": "Losses",
                         "pts": "Save percentage"}[key]
                        + f" ({ls_tip.lower()})")
                else:
                    item.setToolTip(ls_tip)
                if is_ls:
                    item.setForeground(QColor(TOKENS["text_soft"]))
            elif key in ("age", "tier", "yrs"):
                item.setTextAlignment(Qt.AlignCenter)
                if key == "tier":
                    item.setForeground(QColor(TOKENS["muted"]))
            elif key == "role":
                item.setForeground(QColor(TOKENS["muted"]))
            self.setItem(row, col, item)

    def _on_double_click(self, row, col):
        item = self.item(row, 1)
        if item is None:
            return
        p = item.data(Qt.UserRole + 1)
        if p is not None:
            self.player_clicked.emit(p)

    def row_player(self, row):
        item = self.item(row, 1)
        if item is None:
            return None
        return item.data(Qt.UserRole + 1)


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

BULK_ACTIONS = {
    "nhl": [("Send to AHL", "ahl", False)],
    "ahl": [("Call Up", "nhl", True), ("Return to Junior", "prospects", False)],
    "prospects": [("Promote to AHL", "ahl", True)],
}

TAB_DEFS = [
    ("nhl", "NHL Roster"),
    ("ahl", "AHL Roster"),
    ("prospects", "Prospects"),
    ("depth", "Depth Chart"),
    ("cap", "Salary Cap"),
]


class _IdentityBand(QFrame):
    """Team identity band: club-colour gradient, crest chip, record,
    cap bar, F/D/G strength. Painted gradient (deep -> soft club
    colour) with a secondary-colour base stripe and abbr watermark."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colours = {}
        self.setMinimumHeight(64)

    def set_colours(self, colours):
        self._colours = colours or {}
        self.update()

    def paintEvent(self, event):
        pt = QPainter(self)
        # A plain panel. The crest carries the club's colour.
        pt.setRenderHint(QPainter.Antialiasing)
        pt.setPen(Qt.NoPen)
        pt.setBrush(QColor(TOKENS["panel"]))
        pt.drawRoundedRect(self.rect(), 10, 10)
        pt.end()


class RosterScreen(BaseScreen):
    """Team roster: NHL / AHL / Prospects / Depth Chart / Salary Cap."""

    title = "Roster"

    def _build_body(self):
        self._headline = QLabel("")
        self._headline.setObjectName("tile-title")
        self._layout.addWidget(self._headline)
        # Density/identity: club strength tiles (was a lone text line)
        self._tiles_host = QWidget()
        self._tiles_lay = QVBoxLayout(self._tiles_host)
        self._tiles_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._tiles_host)

        # Captaincy-crisis banner (hidden unless a crisis is detected).
        self._crisis_banner = QPushButton("")
        self._crisis_banner.setCursor(Qt.PointingHandCursor)
        self._crisis_banner.setStyleSheet(
            f"QPushButton {{ background: {TOKENS['danger_bg']}; color: {TOKENS['danger_light']}; "
            f"font-size: 13px; font-weight: 700; border: 1px solid {TOKENS['danger_bg']}; "
            "border-radius: 6px; padding: 8px; text-align: left; } "
            f"QPushButton:hover {{ background: {TOKENS['danger_bg']}; }}")
        # NOTE: QPushButton has no setWordWrap() in Qt -- calling it raises
        # AttributeError and kills _build_body(). Banner text stays single-line.
        self._crisis_banner.clicked.connect(
            lambda: self._try_navigate("morale"))
        self._crisis_banner.hide()
        self._layout.addWidget(self._crisis_banner)

        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)

        # --- table tabs ---
        self._views = {}
        for key, label in TAB_DEFS[:3]:
            view = self._make_table_view(key)
            self._tabs.addTab(view["widget"], label)
            self._views[key] = view

        # --- depth chart ---
        depth_w = QWidget()
        depth_layout = QVBoxLayout(depth_w)
        self._depth_scroll = QScrollArea()
        self._depth_scroll.setWidgetResizable(True)
        self._depth_inner = QWidget()
        self._depth_layout = QVBoxLayout(self._depth_inner)
        # Minimum-size constraint: units scroll instead of squishing
        # their rows to fit the viewport (merge fix).
        self._depth_layout.setSizeConstraint(QLayout.SetMinimumSize)
        self._depth_layout.setSpacing(8)
        self._depth_scroll.setWidget(self._depth_inner)
        depth_layout.addWidget(self._depth_scroll, 1)
        self._tabs.addTab(depth_w, "Depth Chart")

        # --- cap ---
        cap_w = QWidget()
        cap_layout = QVBoxLayout(cap_w)
        self._cap_overview = QLabel("")
        self._cap_overview.setWordWrap(True)
        cap_layout.addWidget(self._cap_overview)
        self._cap_bar = QProgressBar()
        self._cap_bar.setRange(0, 1000)
        self._cap_bar.setTextVisible(False)
        self._cap_bar.setFixedHeight(10)
        cap_layout.addWidget(self._cap_bar)
        self._cap_table = QTableWidget()
        self._cap_table.setColumnCount(8)
        self._cap_table.setHorizontalHeaderLabels(
            ["Player", "Pos", "OVR", "Age", "Cap Hit", "% of Cap",
             "Yrs", "Clauses"])
        self._cap_table.verticalHeader().setVisible(False)
        self._cap_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._cap_table.setSelectionBehavior(QTableWidget.SelectRows)
        from .base import apply_table_layout
        apply_table_layout(self._cap_table,
                           [248, 56, 64, 52, 110, 84, 52, 150])
        self._cap_table.setSortingEnabled(True)
        self._cap_table.cellDoubleClicked.connect(self._on_cap_double_click)
        self._cap_table.cellClicked.connect(
            lambda r, c: c == 0 and self._on_cap_double_click(r, c))
        cap_layout.addWidget(self._cap_table, 1)
        self._tabs.addTab(cap_w, "Salary Cap")

        self._tabs.currentChanged.connect(self._on_tab_changed)

    # -- table view construction -------------------------------------------

    def _make_table_view(self, key):
        w = QWidget()
        view_table = []
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(6)

        # toolbar: filters + search
        # The farm and prospect lists have more buttons than a laptop
        # screen is wide: theirs wrap.
        toolbar = QHBoxLayout() if key == "nhl" else FlowLayout()
        toolbar.setSpacing(12)
        filters = {"pos": "All", "age": "All", "ovr": "All", "search": ""}
        toolbar.addWidget(QLabel("Pos"))
        toolbar.addWidget(self._make_pills(
            ["All", "F", "D", "G"], "All",
            lambda v: self._set_filter(key, "pos", v)))
        toolbar.addWidget(QLabel("Age"))
        toolbar.addWidget(self._make_pills(
            ["All", "U23", "23-29", "30+"], "All",
            lambda v: self._set_filter(key, "age", v)))
        toolbar.addWidget(QLabel("OVR"))
        toolbar.addWidget(self._make_pills(
            ["All", "70+", "80+", "90+"], "All",
            lambda v: self._set_filter(key, "ovr", v)))
        search = QLineEdit()
        search.setPlaceholderText("Search name...")
        search.setMaximumWidth(200)
        search.textChanged.connect(
            lambda t: self._set_filter(key, "search", t))
        toolbar.addWidget(search)
        if key == "nhl":
            toolbar.addStretch()
        # bulk actions share the filter row (one dense toolbar,
        # the freed row height goes to the table)
        bulk_bar = toolbar
        for label, to, primary in BULK_ACTIONS[key]:
            btn = QPushButton(label)
            if primary:
                btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda checked=False, _to=to, _key=key: self._bulk_move(
                    _key, _to))
            bulk_bar.addWidget(btn)
        if key == "nhl":
            cols = QPushButton("Columns")
            cols.setToolTip("Choose the columns the roster shows")
            cols.clicked.connect(lambda _c=False: view_table[0].columns_menu(
                cols).exec(cols.mapToGlobal(cols.rect().bottomLeft())))
            bulk_bar.addWidget(cols)
            edit = QPushButton("Edit Lines")
            edit.setObjectName("primary-btn")
            edit.clicked.connect(lambda: self._try_navigate("lines"))
            bulk_bar.addWidget(edit)
        layout.addLayout(toolbar)

        # table
        table = RosterTable()
        view_table.append(table)
        table.player_clicked.connect(self._open_profile)
        table.cellClicked.connect(
            lambda r, c, _key=key: self._on_cell_clicked(_key, r, c))
        table.customContextMenuRequested.connect(
            lambda pos, _key=key: self._on_context_menu(_key, pos))
        empty = QLabel("")
        empty.setWordWrap(True)
        style_text(empty, "muted", 14, 700)
        empty.hide()
        layout.addWidget(empty)
        layout.addWidget(table, 1)

        # summary
        summary = QLabel("")
        style_text(summary, "muted", 12)
        layout.addWidget(summary)

        return {"widget": w, "table": table, "filters": filters,
                "summary": summary, "players": [], "empty": empty}

    def _make_pills(self, values, default, on_change):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        group = QButtonGroup(self)
        for v in values:
            b = QPushButton(str(v))
            b.setCheckable(True)
            b.setChecked(v == default)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("chip-btn")
            group.addButton(b)
            b.clicked.connect(lambda checked, _v=v: on_change(_v))
            h.addWidget(b)
        return w

    def _try_navigate(self, name):
        try:
            self.navigate_to(name)
        except Exception:
            modal.information(
                self, name.title(),
                f"The {name} screen is not available in this build yet.")

    # -- data ---------------------------------------------------------------

    def _resolve_gm(self):
        return (safe_call(lambda: getattr(self.game, "game_manager", None),
                          context="roster/resolve_gm")
                or self.game)

    def _user_team(self):
        gm = self._resolve_gm()
        return (safe_call(lambda: gm.user_team,
                          context="roster/user_team")
                or safe_call(lambda: getattr(self.game, "user_team", None),
                             context="roster/user_team_fallback"))

    def _team_lists(self):
        team = self._user_team()
        if team is None:
            return [], [], []
        nhl = safe_call(lambda: list(team.roster), [],
                        context="roster/team_lists") or []
        ahl = safe_call(lambda: list(getattr(team, "ahl_roster", [])),
                        [], context="roster/team_lists") or []
        pros = safe_call(lambda: list(getattr(team, "prospects", [])),
                         [], context="roster/team_lists") or []
        return nhl, ahl, pros

    def refresh(self):
        self._update_headline()  # club colours first: pills/avatars
        self._load_table("nhl")
        self._load_table("ahl")
        self._load_table("prospects")
        self._load_depth()
        self._load_cap()
        self._update_crisis_banner()

    def _update_crisis_banner(self):
        """Show a captaincy-crisis banner when the room is in crisis."""
        try:
            self._crisis_banner.hide()
            team = self._user_team()
            if team is None:
                return
            gm = self._resolve_gm()
            league = safe_call(lambda: getattr(gm, "league", None), context="roster/load_league")
            crisis = None
            try:
                _dr = importlib.import_module("dressing_room")
                # Prefer a stored crisis flag; fall back to live detection.
                dr = _dr.ensure_dressing_room_fields(team)
                if dr.get("captaincy_crisis"):
                    detail = dict(dr.get("captaincy_crisis_detail") or {})
                    crisis = {"captain_name": detail.get("captain_name", ""),
                              "severity": detail.get("severity", 1)}
                else:
                    hit = _dr.detect_captaincy_crisis(team, league)
                    if hit is not None:
                        crisis = {"captain_name": hit.get("captain_name", ""),
                                  "severity": hit.get("severity", 1)}
            except Exception:
                crisis = None
            if not crisis:
                return
            sev = "\U0001F534" * max(1, int(crisis.get("severity", 1) or 1))
            cap = crisis.get("captain_name", "") or "your captain"
            self._crisis_banner.setText(
                f"{sev}  Captaincy crisis: {cap} is losing the room.  "
                f"Click to open Morale →")
            self._crisis_banner.show()
        except Exception:
            try:
                self._crisis_banner.hide()
            except Exception:
                pass

    def _update_headline(self):
        """Team identity band: gradient + crest + record + cap bar
        + F/D/G strength. Also stamps club colours onto the tables
        (jersey pills, avatars, group headers)."""
        _nhl, _ahl, _pros = self._team_lists()
        counts = {"nhl": len(_nhl), "ahl": len(_ahl),
                  "prospects": len(_pros)}
        self._headline.hide()
        try:
            from .base import clear_layout as _cl, _ovr, _pos
            from native_ui.team_colors import colors
            team = self._user_team()
            roster = list(getattr(team, "roster", []) or []) if team else []
            c = colors(getattr(team, "team_name", "") if team else "")
            for view in self._views.values():
                view["table"].team_colours = c
                # POT one source: same perceiving club the dressing
                # room PlayerTable/depth rows pass, so a player's
                # band cannot differ between own screens.
                view["table"].team = team
            top = sorted(roster, key=_ovr, reverse=True)

            def avg(pool):
                return round(sum(_ovr(p) for p in pool) / len(pool)) \
                    if pool else None

            fwds = [p for p in top if _pos(p) in ("LW", "C", "RW")]
            defs = [p for p in top if _pos(p) in ("LD", "RD", "D")]
            goal = [p for p in top if _pos(p) == "G"]
            w = int(getattr(team, "wins", 0) or 0) if team else 0
            l = int(getattr(team, "losses", 0) or 0) if team else 0
            otl = int(getattr(team, "ot_losses", 0) or 0) if team else 0
            pts = 2 * w + otl + getattr(team, "bonus_points", 0)
            record = (f"{w}-{l}-{otl} · {pts} pts"
                      if w + l + otl else "Preseason · 0-0-0")
            place = " · ".join(x for x in (
                getattr(team, "division", "") if team else "",
                getattr(team, "conference", "") if team else "") if x)
            # Cap: canonical breakdown, salary-sum fallback.
            cap_total = cap_used = None
            try:
                from salary_cap_system import cap_breakdown
                bd = cap_breakdown(team)
                cap_total, cap_used = bd["cap"], bd["total"]
            except Exception:
                if team is not None:
                    cap_total = int(getattr(team, "salary_cap", 0) or 0) \
                        or 104_000_000
                    cap_used = sum(_player_salary(p) for p in roster)
            mor = [int(getattr(p, "morale", 0) or 0) for p in roster]
            best = (f"{getattr(top[0], 'full_name', '—')} {_ovr(top[0])}"
                    if top else "—")

            _cl(self._tiles_lay)
            band = _IdentityBand()
            band.set_colours(c)
            h = QHBoxLayout(band)
            h.setContentsMargins(12, 8, 14, 10)
            h.setSpacing(14)
            # Crest chip: abbr disc in club colours.
            crest = QLabel(c["abbr"])
            crest.setAlignment(Qt.AlignCenter)
            crest.setFixedSize(46, 46)
            crest.setStyleSheet(
                f"background:{TOKENS['panel_alt']}; color:{c['primary']};"
                f"border:2px solid {c['primary']}; border-radius:23px;"
                "font-size:14px; font-weight:900;")
            h.addWidget(crest, 0, Qt.AlignVCenter)
            # Name / record / context.
            mid = QVBoxLayout()
            mid.setSpacing(2)
            name = QLabel(getattr(team, "team_name", "") if team else "")
            style_text(name, "text_strong", 18, 900,
                       extra="background:transparent; letter-spacing:0.5px;")
            mid.addWidget(name)
            # Record and date are in the page header.
            framed = getattr(self.main_window, "sidebar", None) is not None
            sub_bits = ([] if framed else [record]) + (
                [place] if place else []) + [
                f"{counts.get('nhl', 0)}/23 NHL · {counts.get('ahl', 0)} "
                f"AHL · {counts.get('prospects', 0)} prospects",
                f"Top-18 {avg(top[:18]) or '—'} OVR · Best {best}"]
            if mor:
                sub_bits.append(
                    f"Room {morale_word(sum(mor) / len(mor)).lower()}")
            sub = QLabel("   ·   ".join(sub_bits))
            style_text(sub, "text_soft", 12, 600,
                       extra="background:transparent;")
            sub.setWordWrap(True)
            mid.addWidget(sub)
            h.addLayout(mid, 1)
            # F/D/G strength bars.
            strength = QVBoxLayout()
            strength.setSpacing(4)
            for label, pool, take in (("F", fwds, 12), ("D", defs, 6),
                                      ("G", goal, 2)):
                value = avg(pool[:take])
                row = QHBoxLayout()
                row.setSpacing(6)
                lab = QLabel(label)
                style_text(lab, "text_soft", 12, 900,
                           extra="background:transparent;")
                lab.setFixedWidth(14)
                row.addWidget(lab)
                bar = QProgressBar()
                bar.setRange(40, 100)  # player-card fill scale
                bar.setValue(max(40, min(100, value or 40)))
                bar.setTextVisible(False)
                bar.setFixedSize(118, 9)
                from native_ui.palette import rating_color
                chunk = rating_color(value or 0)
                bar.setStyleSheet(
                    f"QProgressBar {{ background:{TOKENS['bg']};"
                    "border:none; border-radius:4px; }"
                    f"QProgressBar::chunk {{ background:{chunk};"
                    "border-radius:4px; }")
                bar.setToolTip(f"{label} strength: top-{take} avg OVR")
                row.addWidget(bar)
                num = QLabel(str(value or "—"))
                style_text(num, "text_strong", 13, 900,
                           extra="background:transparent;")
                num.setFixedWidth(28)
                row.addWidget(num)
                strength.addLayout(row)
            h.addLayout(strength)
            # Cap bar.
            if cap_total:
                space = cap_total - (cap_used or 0)
                cap_box = QVBoxLayout()
                cap_box.setSpacing(4)
                cap_lab = QLabel(
                    f"Cap space  <b>{_fmt_money(space)}</b>")
                style_text(cap_lab,
                           "danger_light" if space < 0 else
                           "warn2" if space < 5_000_000 else "text_soft",
                           12, 700, extra="background:transparent;")
                cap_box.addWidget(cap_lab)
                cap_bar = QProgressBar()
                cap_bar.setRange(0, 1000)
                cap_bar.setValue(int(min(1000, max(
                    0, (cap_used or 0) / cap_total * 1000))))
                cap_bar.setTextVisible(False)
                cap_bar.setFixedSize(196, 10)
                chunk = (TOKENS["danger"] if space < 0 else
                         TOKENS["warn2"] if space < 5_000_000
                         else TOKENS["muted_blue"])
                cap_bar.setStyleSheet(
                    f"QProgressBar {{ background:{TOKENS['bg']};"
                    "border:none; border-radius:5px; }"
                    f"QProgressBar::chunk {{ background:{chunk};"
                    "border-radius:5px; }")
                cap_bar.setToolTip(
                    f"Payroll {_fmt_money(cap_used or 0)} of "
                    f"{_fmt_money(cap_total)} cap")
                cap_box.addWidget(cap_bar)
                cap_sub = QLabel(
                    f"{_fmt_money(cap_used or 0)} / "
                    f"{_fmt_money(cap_total)}")
                style_text(cap_sub, "muted", 11,
                           extra="background:transparent;")
                cap_box.addWidget(cap_sub)
                h.addLayout(cap_box)
            self._tiles_lay.addWidget(band)
            self._identity_band = band
        except Exception as e:
            print(f"[roster] identity band failed: {e}")

    def _role_map(self):
        """player id -> human role from the saved lineup (Line 1, PP1...).
        Internal slot ids are translated, never shown raw."""
        team = self._user_team()
        # Same synced source as Depth/Lines: scrub materializes nested
        # and flatten rewrites native keys, so ROLE cannot go stale
        # against the dressed lines.
        lineup = synced_lineup(team) if team else {}
        roles = {}
        # Native slot keys only; sim keys (F1_LW, PP1_F_LW, D1_L) are
        # the same assignments in engine spelling and must not double up.
        native = re.compile(
            r"^(LW|C|RW)[1-4]$|^D[1-6]$|^G[12]$"
            r"|^(PP|PK)[12]_(LW|C|RW|D[12]|F[12])$")
        # ES role wins; special teams appended. Sort so ES lands first.
        for slot, player in sorted(lineup.items(),
                                   key=lambda kv: "_" in str(kv[0])):
            if player is None or not native.match(str(slot)):
                continue
            pid = str(getattr(player, "id", ""))
            label = slot_label(slot)
            if pid not in roles:
                roles[pid] = label.split(" · ")[0]
            elif ("Power Play" in label or "Penalty Kill" in label) \
                    and label.split(" · ")[0] not in roles[pid]:
                roles[pid] += " + " + label.split(" · ")[0].replace(
                    "Power Play ", "PP").replace("Penalty Kill ", "PK")
        return roles

    def _on_tab_changed(self, idx):
        key = TAB_DEFS[idx][0]
        # Lane B: "AHL Roster" means the affiliate roster table (the
        # user team's ahl_roster, loaded by _load_table below) -- it
        # used to bounce to the AHL standings screen, so the tab
        # never showed a roster. Standings live on Club > AHL.
        if key in self._views:
            self._load_table(key)
        elif key == "depth":
            self._load_depth()
        elif key == "cap":
            self._load_cap()

    # -- table tabs ----------------------------------------------------------

    def _load_table(self, key):
        view = self._views[key]
        nhl, ahl, pros = self._team_lists()
        players = {"nhl": nhl, "ahl": ahl, "prospects": pros}[key]
        view["players"] = list(players)
        self._render_table(key)

    def _set_filter(self, key, name, value):
        self._views[key]["filters"][name] = value
        self._render_table(key)

    def _filtered(self, key):
        f = self._views[key]["filters"]
        out = []
        for p in self._views[key]["players"]:
            if f["pos"] != "All":
                pos = _clean_position(safe_call(lambda: getattr(
                    p, "primary_position", ""), "", context="roster/get_primary_position"))
                if _pos_group(pos) != f["pos"]:
                    continue
            age = safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="roster/get_age")
            if f["age"] == "U23" and age >= 23:
                continue
            if f["age"] == "23-29" and (age < 23 or age > 29):
                continue
            if f["age"] == "30+" and age < 30:
                continue
            if f["ovr"] != "All" and _player_ovr(p) < int(f["ovr"].rstrip("+")):
                continue
            if f["search"]:
                name = safe_call(lambda: getattr(p, "full_name", ""), "", context="roster/get_full_name")
                if f["search"].lower() not in str(name).lower():
                    continue
            out.append(p)
        return out

    def _render_table(self, key):
        view = self._views[key]
        players = self._filtered(key)
        if key == "nhl":
            view["table"].role_map = self._role_map()
        else:
            view["table"].role_map = {
                str(getattr(p, "id", "")): (
                    str(getattr(p, "playing_where", "") or "")
                    or ("AHL" if key == "ahl" else "Prospect"))
                for p in view["players"]}
        view["table"].set_players(players)
        n = len(view["players"])
        note = ""
        if getattr(view["table"], "_morale_unvaried", False) and players:
            note = ("  ·  Morale shown as a word: the room starts at one "
                    "seeded level and differentiates with results/role")
        ls_note = ("  ·  GP/G-W/A-L/PTS-SV% are last season (LS) — "
                   "no games played yet"
                   if getattr(view["table"], "stats_ls", False) else "")
        _empty_msgs = {
            "nhl": "No NHL players on the roster yet.",
            "ahl": "No players assigned to the AHL affiliate yet — "
                   "send players down from the NHL Roster tab.",
            "prospects": "No prospects in the system yet — they arrive "
                         "through the entry draft and junior signings."}
        if players:
            view["empty"].hide()
        else:
            view["empty"].setText(
                _empty_msgs[key] if n == 0 else
                "No players match the current filters.")
            view["empty"].show()
        view["summary"].setText(
            f"{len(players)} shown  ·  {n} total{ls_note}"
            f"  ·  POT is the scout band, not an exact ceiling{note}")

    # -- jersey editing -------------------------------------------------------

    def _on_cell_clicked(self, key, row, col):
        if col == 1:  # player name: single-click opens profile
            player = self._views[key]["table"].row_player(row)
            if player is not None:
                self._open_profile(player)
            return
        if col != 0:  # jersey column edits; other columns just select
            return
        table = self._views[key]["table"]
        player = table.row_player(row)
        if player is None:
            return
        if change_jersey(self, self._resolve_gm(), self._user_team(), player):
            self._render_table(key)

    # -- context menu ----------------------------------------------------------

    def _on_context_menu(self, key, pos):
        table = self._views[key]["table"]
        index = table.indexAt(pos)
        if not index.isValid():
            return
        player = table.row_player(index.row())
        if player is None:
            return
        menu = QMenu(self)
        menu.addAction("View Profile",
                       lambda: self._open_profile(player))
        menu.addAction("Add to Trade Block",
                       lambda: self._add_trade_block(player))
        # Unsigned prospect: ELC is the only route -- "Contract
        # Extension" opened a dialog that could never submit.
        if getattr(player, "contract", None) is not None:
            menu.addAction("Contract Extension",
                           lambda: self._open_contracts(player))
        # IR place/activate -- mirrors EntityContextMenu.player_menu.
        try:
            import ir_system as _irs
            _ir_status = _irs.ir_status_of(player)
        except Exception:
            _ir_status = "None"
        if _ir_status in ("IR", "LTIR"):
            menu.addAction(f"Activate from {_ir_status}",
                           lambda: self._ir_activate(player))
        else:
            menu.addAction("Place on IR",
                           lambda: self._ir_place(player, "IR"))
            menu.addAction("Place on LTIR",
                           lambda: self._ir_place(player, "LTIR"))
        if key == "prospects" and getattr(player, "contract", None) is None:
            menu.addAction("Offer ELC",
                           lambda: self._open_contracts(player, elc=True))
        menu.exec(table.viewport().mapToGlobal(pos))

    def _open_profile(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            try:
                self.navigate_to("player")
            except Exception:
                pass

    def _add_trade_block(self, player):
        """Right-click 'Add to Trade Block': open the TradeBlockScreen
        with the player on the block. Delegates to the shared context-
        menu helper so both right-click paths run the same code."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._add_trade_block(
                self.main_window, self.game, player)
        except Exception as e:
            modal.warning(self, "Trade Block",
                                f"Could not open the trade block: {e}")

    def _open_contracts(self, player, elc=False):
        """Right-click 'Contract Extension' / 'Offer ELC': open the Contracts
        screen deep-linked to the player via set_player(player, elc=...),
        following the main_window.show_player deep-link pattern. The player
        and ELC/extension mode are no longer discarded on navigation."""
        try:
            self.navigate_to("contracts")
            scroll = self.main_window._screens.get("contracts")
            inner = scroll.widget() if scroll is not None and hasattr(
                scroll, "widget") else scroll
            setter = getattr(inner, "set_player", None)
            if callable(setter):
                setter(player, elc=elc)
            else:
                raise RuntimeError("contracts screen has no set_player")
        except Exception:
            what = "an entry-level contract" if elc else "a contract extension"
            name = safe_call(lambda: getattr(player, "full_name", "?"), "?", context="roster/get_full_name")
            modal.information(
                self, "Contracts",
                f"Offer {what} to {name} on the Contracts screen, "
                f"which is not available in this build yet.")

    def _ir_place(self, player, kind):
        """Place a player on IR/LTIR. Delegates to the shared context-menu
        helper so both right-click paths run the same code."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._ir_place(self.main_window, player, kind)
        except Exception as e:
            modal.warning(self, "Injured Reserve",
                                f"Could not place on {kind}: {e}")

    def _ir_activate(self, player):
        """Activate a player off IR/LTIR. Delegates to the shared helper."""
        try:
            from ..widgets.context_menu import EntityContextMenu
            EntityContextMenu._ir_activate(self.main_window, player)
        except Exception as e:
            modal.warning(self, "Injured Reserve",
                                f"Could not activate: {e}")

    # -- bulk moves ------------------------------------------------------------

    def _selected_players(self, key):
        table = self._views[key]["table"]
        rows = {i.row() for i in table.selectedIndexes()}
        return [table.row_player(r) for r in sorted(rows)
                if table.row_player(r) is not None]

    def _bulk_move(self, key, to):
        players = self._selected_players(key)
        if not players:
            modal.information(
                self, "Roster Move", "Select players first.")
            return
        dest = {"nhl": "NHL", "ahl": "AHL", "prospects": "prospects"}[to]
        ok = modal.question(
            self, "Roster Move",
            f"Move {len(players)} player(s) to {dest}?")
        if ok != QMessageBox.Yes:
            return
        moved, errors = self._move_players(players, key, to)
        if errors:
            modal.warning(
                self, "Roster Move",
                f"Moved {moved}. Some moves blocked:\n" + "\n".join(errors))
        elif moved:
            modal.information(
                self, "Roster Move", f"Moved {moved} player(s).")
        for k in self._views:
            self._load_table(k)
        self._update_headline()

    def _move_players(self, players, frm, to):
        """CBA-validated roster moves. Port of execute_roster_move
        (web_ui/screens/roster.py) -- runs synchronously on the Qt thread.

        Move-type matrix (each with its own validation):
          prospects -> nhl/ahl : promotion (ELC gate, CHL-NHL agreement,
                                 23-man NHL limit)
          ahl -> nhl           : recall (23-man NHL limit, AHL
                                 paper-transaction gate)
          nhl -> ahl           : demotion (waiver check: eligible players
                                 go on the 2-day wire and stay rostered;
                                 exempt players go straight down)
          nhl/ahl -> prospects : junior return (junior-aged CHL check)

        All mutations go through Team.remove_player / Team.add_player so
        team_name, last_team_name, season-history stints, and history stay
        consistent (direct list surgery skipped all of these -- and the old
        src.remove() even operated on a list() copy, duplicating players
        instead of moving them).

        Affiliate sync: none needed. AHL clubs are level-2 Team shells that
        own no players of their own -- ahl_league.py reads the farm roster
        dynamically as ahl_team.parent_team.ahl_roster (the NHL club's own
        list, the sole source of truth). Mutating the NHL club's lists in
        place via the Team APIs keeps the affiliate view current
        automatically.

        NHL capacity uses roster_limits.active_roster_count (excludes
        IR/LTIR, on-waivers, emergency fillers, and players without active
        contracts) against roster_limits.ACTIVE_ROSTER_MAX.

        Waiver eligibility is tri-state: eligible -> 2-day wire placement
        (player stays rostered); exempt -> direct demotion via the Team
        APIs; unknown (lookup failure) -> the demotion is BLOCKED with a
        visible error instead of silently bypassing waivers.
        """
        team = self._user_team()
        if team is None:
            return 0, ["no team"]
        if frm == to:
            # OBS-4: no-op move -- the players are already on the
            # destination roster. Skip every CBA check (including the
            # NHL capacity gate, which would otherwise fire a bogus
            # "roster full" error on an NHL->NHL non-move) and skip the
            # remove/add cycle, which would stamp spurious history
            # stints for a move that changed nothing.
            return 0, []
        src_map = {
            "nhl": safe_call(lambda: list(team.roster), [],
                             context="roster/move_src_lists") or [],
            "ahl": safe_call(lambda: list(getattr(team, "ahl_roster", [])),
                             [], context="roster/move_src_lists") or [],
            "prospects": safe_call(
                lambda: list(getattr(team, "prospects", [])), [],
                context="roster/move_src_lists") or [],
        }
        src = src_map.get(frm, [])
        # Team.add_player roster_type values ("roster" = NHL).
        roster_type = {"nhl": "roster", "ahl": "ahl",
                       "prospects": "prospects"}.get(to)
        if roster_type is None:
            return 0, ["bad destination"]
        by_id = {str(safe_call(lambda: getattr(p, "id", ""), "",
                                   context="roster/move_player_lookup")): p
                 for p in src}
        wanted = [by_id.get(str(safe_call(lambda: getattr(p, "id", ""),
                                          context="roster/move_player_lookup")))
                  for p in players]
        wanted = [p for p in wanted if p is not None]
        try:
            import game_classes as _gc
        except Exception:
            _gc = None
        moved, errors = 0, []
        _gm_live = getattr(self.game, "game_manager", None) or self.game
        if getattr(_gm_live, "mp_client", None) is not None \
                and getattr(_gm_live, "mp_host", None) is None:
            # Multiplayer client: the host owns the roster and checks the
            # rules. A move made only here would vanish at the next sync.
            action = {("ahl", "nhl"): "call_up",
                      ("nhl", "ahl"): "send_to_minors",
                      ("nhl", "prospects"): "return_to_junior",
                      ("ahl", "prospects"): "return_to_junior",
                      }.get((frm, to))
            if action is None:
                return 0, ["In multiplayer the host signs prospects to "
                           "the club; this move isn't sent yet."]
            for player in wanted:
                if self._mp_route(action, {
                        "player_id": str(getattr(player, "id", ""))}):
                    moved += 1
            return moved, errors
        is_promotion = frm == "prospects" and to in ("nhl", "ahl")
        is_recall = frm == "ahl" and to == "nhl"
        is_demotion = frm == "nhl" and to == "ahl"
        is_junior_return = frm in ("nhl", "ahl") and to == "prospects"
        for player in wanted:
            name = safe_call(lambda: getattr(player, "full_name", "?"), "?",
                             context="roster/move_player_name")
            # --- NHL active-roster limit: EVERY move into the NHL,
            # --- regardless of source (promotion OR recall). Canonical
            # --- count excludes IR/LTIR, on-waivers, emergency fillers,
            # --- and players without active contracts.
            if to == "nhl":
                try:
                    import roster_limits as _rl
                    _active_n = _rl.active_roster_count(team)
                    _active_max = _rl.ACTIVE_ROSTER_MAX
                except Exception:
                    _active_n = len(
                        safe_call(lambda: list(team.roster), [],
                                  context="roster/active_count_fallback")
                        or [])
                    _active_max = 23
                if _active_n >= _active_max:
                    errors.append(f"{name}: NHL roster full ({_active_max})")
                    continue
            if is_promotion:
                if to == "ahl" and _gc is not None:
                    try:
                        if not _gc.prospect_ahl_eligible(player):
                            errors.append(
                                f"{name}: not AHL-eligible "
                                f"(CHL-NHL agreement)")
                            continue
                    except Exception:
                        pass
                if getattr(player, "contract", None) is None:
                    errors.append(
                        f"{name}: needs an entry-level contract first")
                    continue
                try:
                    player.playing_where = "NHL" if to == "nhl" else "AHL"
                except Exception:
                    pass
            elif is_recall:
                # New-CBA paper-transaction rule (mirrors windows.py
                # move_player): a player assigned to the AHL must play at
                # least one game down there before he can be recalled.
                try:
                    import ahl_system as _ahl_gate
                    _block = _ahl_gate.ahl_recall_block_reason(player)
                except Exception:
                    _block = None
                if _block:
                    errors.append(f"{name}: recall blocked ({_block})")
                    continue
                try:
                    player.playing_where = "NHL"
                except Exception:
                    pass
            elif is_demotion:
                # Waiver check (mirrors waivers.py _place_on_waivers /
                # _demote_exempt): eligible players go on the 2-day wire
                # and STAY rostered -- the move does not complete here.
                # Exempt players go straight down via the Team APIs below.
                #
                # Tri-state: eligible -> wire; exempt -> direct demotion;
                # unknown (lookup failure) -> BLOCK with a visible error.
                # Treating "unknown" as exempt would silently bypass
                # waivers, so it must never fall through to the direct
                # demotion path.
                try:
                    import waiver_logic as _wl
                    _eligible = bool(_wl.is_waiver_eligible(player))
                except Exception as e:
                    errors.append(
                        f"{name}: waiver eligibility check failed "
                        f"({e or 'unknown error'}) -- demotion blocked")
                    continue
                if _eligible:
                    try:
                        from .waivers import _place_on_waivers as _pow
                        ok, msg = _pow(self.game, player)
                    except Exception as e:
                        ok, msg = False, str(e)
                    if ok:
                        errors.append(
                            f"{name}: placed on waivers (2-day wire) -- "
                            f"stays on NHL roster until he clears")
                    else:
                        errors.append(
                            f"{name}: waiver placement failed "
                            f"({msg or 'unknown error'})")
                    continue
                from .waivers import _demote_exempt
                ok, msg = _demote_exempt(self.game, player)
                if ok:
                    moved += 1
                else:
                    errors.append(msg)
                continue
            elif is_junior_return:
                if getattr(player, "contract", None) is not None \
                        and _gc is not None:
                    try:
                        track = _gc.junior_track_of(player)
                        jage = int(getattr(player, "age", 20) or 20)
                        if not (track == "CHL" and jage < 20):
                            errors.append(
                                f"{name}: only junior-aged CHL prospects "
                                f"can return to junior")
                            continue
                    except Exception:
                        pass
                try:
                    if _gc is not None:
                        player.playing_where = _gc.junior_assignment_label(
                            player)
                    else:
                        player.playing_where = "Junior"
                except Exception:
                    pass
            # --- Execute via the Team APIs (never raw list surgery) ---
            if is_recall:
                import roster_limits as _rl_cap
                if not _rl_cap.recall_fits_cap(team, player):
                    player.playing_where = "AHL"
                    errors.append(
                        f"{name}: not enough cap space to recall him")
                    continue
            try:
                team.remove_player(player)
                team.add_player(player, roster_type)
                moved += 1
            except Exception as e:
                errors.append(f"{name}: move failed ({e})")
        return moved, errors

    # -- depth chart -------------------------------------------------------------

    def _lines_units(self, team):
        # Synced stored lineup only; never regenerate best_lines here.
        return _group_lineup(synced_lineup(team))

    def _load_depth(self):
        """Depth Chart soul pass (lane B follow-up): same people-rows
        as the roster table -- face/# chip, pos pill, OVR tier, POT
        band, form/morale/health -- grouped FORWARDS / DEFENCE /
        GOALIES in club colours, filling the screen in two columns.
        Dressed slots come ONLY from _lines_units (lineup_source,
        the synced Lines source); undressed roster players are shown
        separately as scratches, never silently dressed."""
        from .base import (player_row_widget, section_header_row,
                           pill_label)
        from native_ui.team_colors import colors, make_chip
        clear_layout(self._depth_layout)
        team = self._user_team()
        if team is None:
            self._depth_layout.addWidget(QLabel("No team loaded."))
            return
        units = self._lines_units(team)
        tc = colors(getattr(team, "team_name", "") or "")
        accent = tc["primary"]
        # Identity strip: club chip + dressed strength, club colours.
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(make_chip(getattr(team, "team_name", "") or "Club"))
        dressed = [slot["player"] for u in units for slot in u["slots"]
                   if slot["player"] is not None]
        if dressed:
            avg = round(sum(_player_ovr(p) for p in dressed) / len(dressed))
            head.addWidget(pill_label(f"DRESSED {len(dressed)} · {avg} OVR",
                                      tc["deep"], "#ffffff"))
        note = QLabel("Synced with Edit Lines — same lineup source. "
                      "Click a player for his profile.")
        style_text(note, "muted", 11)
        note.setWordWrap(True)
        head.addWidget(note, 1)
        self._depth_layout.addLayout(head)
        if not units:
            self._depth_layout.addWidget(QLabel(
                "No lines set — open Edit Lines to dress a lineup."))
            self._depth_layout.addStretch()
            return

        def unit_card(unit):
            frame = QFrame()
            frame.setObjectName("tile")
            frame.setStyleSheet(
                f"QFrame#tile {{ border-top: 3px solid {accent}; }}")
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(4)
            ovrs = [_player_ovr(slot["player"]) for slot in unit["slots"]
                    if slot["player"] is not None]
            right = (f"{round(sum(ovrs) / len(ovrs))} OVR avg"
                     if ovrs else "empty")
            fl.addLayout(section_header_row(unit["label"], accent, right))
            for slot in unit["slots"]:
                player = slot["player"]
                if player is not None:
                    fl.addWidget(player_row_widget(
                        player, tc, team=team, slot=slot["slot"],
                        on_click=self._open_profile))
                else:
                    empty = QLabel(f"{slot['slot']} — empty slot")
                    style_text(empty, "faint", 12, 600)
                    empty.setStyleSheet(
                        f"border: 1px dashed {TOKENS['border_strong']};"
                        "border-radius: 6px; padding: 8px;")
                    fl.addWidget(empty)
            return frame

        # Two columns fill the screen: forward lines left,
        # pairings + goalies + scratches right (no black void).
        cols = QHBoxLayout()
        cols.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(8)
        right_col = QVBoxLayout()
        right_col.setSpacing(8)
        left.addLayout(section_header_row("Forwards", accent))
        right_col.addLayout(section_header_row("Defence · Goalies", accent))
        for unit in units:
            (left if unit["group"] == "forwards" else right_col)\
                .addWidget(unit_card(unit))
        dressed_ids = {str(getattr(p, "id", id(p))) for p in dressed}
        scratches = [p for p in list(getattr(team, "roster", []) or [])
                     if str(getattr(p, "id", id(p))) not in dressed_ids]
        scratches.sort(key=_player_ovr, reverse=True)
        if scratches:
            frame = QFrame()
            frame.setObjectName("tile")
            frame.setStyleSheet(
                f"QFrame#tile {{ border-top: 3px solid "
                f"{TOKENS['border_strong']}; }}")
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(4)
            fl.addLayout(section_header_row(
                "Scratches / extra", TOKENS["muted"],
                f"{len(scratches)} undressed"))
            for player in scratches:
                fl.addWidget(player_row_widget(
                    player, tc, team=team, on_click=self._open_profile))
            right_col.addWidget(frame)
        left.addStretch()
        right_col.addStretch()
        cols.addLayout(left, 1)
        cols.addLayout(right_col, 1)
        self._depth_layout.addLayout(cols, 1)

    # -- salary cap ---------------------------------------------------------------

    def _load_cap(self):
        team = self._user_team()
        if team is None:
            self._cap_overview.setText("No team loaded.")
            return
        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(team)
            cap = bd["cap"]
            total = bd["total"]
            space = bd["space"]
            dead = bd["dead_cap"]
            extra = {
                "Retained": bd.get("seeded_retained", 0),
                "Overage": bd.get("seeded_overage", 0),
                "Buyouts": bd.get("seeded_buyout", 0),
            }
        except Exception:
            cap = safe_call(lambda: getattr(team, "salary_cap", 104_000_000),
                        104_000_000, context="roster/get_salary_cap") or 104_000_000
            nhl, _, _ = self._team_lists()
            total = sum(_player_salary(p) for p in nhl)
            space = cap - total
            dead = 0
            extra = {}
        pct = round(total / cap * 100, 1) if cap else 0
        self._cap_bar.setValue(int(min(100, pct) * 10))
        # Over the cap must read red, not calm blue (header band
        # already does; this bar disagreed with it).
        _chunk = TOKENS["danger"] if space < 0 else "#f1f5f9"
        self._cap_bar.setStyleSheet(
            "QProgressBar { background: " + TOKENS["surface"] + ";"
            " border: none; border-radius: 5px; }"
            "QProgressBar::chunk { background: " + _chunk + ";"
            " border-radius: 5px; }")

        lines = [
            f"Salary Cap: {_fmt_money(cap)}",
            f"Payroll: {_fmt_money(total)}  ({pct}%)",
            f"Cap Space: {_fmt_money(space)}",
        ]
        if dead:
            lines.append(f"Dead Cap: {_fmt_money(dead)}")
        for k, v in extra.items():
            if v:
                lines.append(f"{k}: {_fmt_money(v)}")
        self._cap_overview.setText("   ·   ".join(lines))

        nhl, _, _ = self._team_lists()
        contracts = []
        for p in nhl:
            c = safe_call(lambda: getattr(p, "contract", None), context="roster/get_contract")
            clauses = []
            if c is not None and safe_call(
                    lambda: bool(getattr(c, "no_movement_clause", False)),
                    False, context="roster/get_no_movement_clause"):
                clauses.append("NMC")
            elif c is not None and safe_call(
                    lambda: bool(getattr(c, "no_trade_clause", False)),
                    False, context="roster/get_no_trade_clause"):
                clauses.append("NTC")
            contracts.append({
                "name": safe_call(lambda: getattr(p, "full_name", "?"), "?", context="roster/get_full_name"),
                "pos": _clean_position(safe_call(lambda: getattr(
                    p, "primary_position", ""), "", context="roster/get_primary_position")),
                "salary": _player_salary(p),
                "ovr": _player_ovr(p),
                "age": safe_call(lambda: getattr(p, "age", "?"), "?",
                                 context="roster/get_age"),
                "yrs": _contract_years(p) if c is not None else "--",
                "clauses": " ".join(clauses),
                "player": p,
            })
        contracts.sort(key=lambda c: c["salary"], reverse=True)

        self._cap_table.setSortingEnabled(False)
        self._cap_table.setRowCount(len(contracts))
        for r, cinfo in enumerate(contracts):
            cells = [cinfo["name"], cinfo["pos"], str(cinfo["ovr"]),
                     str(cinfo["age"]), _fmt_money(cinfo["salary"]),
                     f"{cinfo['salary'] / cap * 100:.1f}%" if cap else "—",
                     str(cinfo["yrs"]), cinfo["clauses"] or "—"]
            for col, text in enumerate(cells):
                item = _SortItem(text)
                if col in (2, 3, 4, 5, 6):
                    item.setData(Qt.UserRole,
                                 {2: cinfo["ovr"], 3: cinfo["age"],
                                  4: cinfo["salary"], 5: cinfo["salary"],
                                  6: cinfo["yrs"]
                                  if cinfo["yrs"] != "--" else 0}[col])
                    item.setTextAlignment(Qt.AlignCenter)
                if col == 0:
                    item.setData(Qt.UserRole + 1, cinfo["player"])
                self._cap_table.setItem(r, col, item)
        self._cap_table.setSortingEnabled(True)

    def _on_cap_double_click(self, row, col):
        item = self._cap_table.item(row, 0)
        if item is None:
            return
        p = item.data(Qt.UserRole + 1)
        if p is not None:
            self._open_profile(p)
