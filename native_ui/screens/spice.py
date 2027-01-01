"""Light-spice components for plain-text screens (Caleb film sweep).

base.bar_panel paints every bar TOKENS["accent"] blue and its rows are
bare text -- on film that read as identical blue bars + text voids on
trade block / shortlist / camp, grey bars on AHL (farm avg OVR ~62-64
is below every absolute tier), and plain tables elsewhere. This module
is the shared fix for the screens in this lane, without touching
base.py (another lane's file):

- spice_bar_panel: coloured tier bars with a word pill (SURPLUS /
  SHORTAGE / TIGHT / ELITE ...), pos pills, team discs and player
  faces where the row is a person. Colour is never the only channel:
  every bar carries its number and a severity/tier word.
- identity_header / spice_empty: disc + name + chips panels so empty
  states (offer sheets) and sparse profiles (manager/GM) fill their
  void with identity instead of a paragraph.
- style_gauge: semantic colour for the default-blue QProgressBars.
- html_* pills: same language inside QLabel rich text (watch side
  lineups), where widgets can't go.
"""
import html as _html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar,
                               QVBoxLayout, QWidget)

from native_ui.wording import sentence
from native_ui.theme import TOKENS, style_text
from .base import POS_PILL, avatar_icon, ovr_pill, pill_label, pos_pill

# (bg, fg) per severity kind -- dark fills like POS_PILL so pills read
# on the dark theme; words carry the meaning, colour reinforces.
SEVERITY = {
    "good": ("#14532d", "#bbf7d0"),
    "warn": ("#713f12", "#fde68a"),
    "bad": ("#7f1d1d", "#fecaca"),
    "gold": ("#e8b34b", "#1a1205"),
    "info": ("#263449", "#f1f5f9"),  # white/neutral, no light blue
    "violet": ("#4c1d95", "#ddd6fe"),
    "neutral": ("#263449", "#c7d0e0"),
}
# Pill fills for the colourblind-safe mode: same words, safe hues.
_SEVERITY_SAFE = {
    "good": ("#00513c", "#d5f5ea"),
    "warn": ("#5c5600", "#fbf6b4"),
    "bad": ("#7a3500", "#ffdcc4"),
}


def _severity(kind):
    from native_ui.palette import COLOURBLIND, palette
    if kind in _SEVERITY_SAFE and palette() is COLOURBLIND:
        return _SEVERITY_SAFE[kind]
    return SEVERITY.get(kind, SEVERITY["neutral"])


def _kind_colour(kind, default=None):
    """Accent for a severity word, in the player's colour mode."""
    from native_ui.palette import semantic
    fixed = {"info": "#f1f5f9", "violet": "#8b5cf6", "neutral": "#64748b"}
    if kind in ("good", "warn", "bad", "gold"):
        return semantic(kind)
    return fixed.get(kind, default)


def tier_colour(value):
    """Absolute OVR-tier colour: the shared attribute ramp
    (red/white/green/gold, palette.rating_color)."""
    from native_ui.palette import rating_color
    return rating_color(value or 0)


def frac_colour(frac):
    """Tier colour by share of the leader -- for metrics whose whole
    league sits in one absolute tier (AHL farm strength ~62-64 avg
    OVR painted every bar grey)."""
    f = float(frac or 0)
    # Same four ramp colours, relative cutoffs: gold near the
    # leader, green strong, white ok, red thin/weak.
    from native_ui.palette import semantic
    return semantic("gold" if f >= 0.92 else "good" if f >= 0.78 else
                    "ok" if f >= 0.42 else "bad")


def frac_word(frac):
    f = float(frac or 0)
    return ("ELITE" if f >= 0.92 else "STRONG" if f >= 0.78 else
            "SOLID" if f >= 0.6 else "MID" if f >= 0.42 else
            "THIN" if f >= 0.25 else "WEAK")


def severity_pill(text, kind="neutral", tooltip=""):
    bg, fg = _severity(kind)
    pill = pill_label(str(text), bg, fg, tooltip)
    pill.setMaximumHeight(24)
    return pill


def team_disc_icon(team_name, size=28):
    """Club disc QIcon: abbr initials in club colour. NOT
    base.team_icon -- that routes through avatar_icon, whose hash
    pick paints a stock portrait face inside the disc."""
    if not team_name:
        return None
    from PySide6.QtGui import QBrush, QFont, QIcon, QPainter, QPixmap
    # The club's own colours: no look repaints them.
    from native_ui.skin import plain
    from PySide6.QtCore import QRectF
    try:
        from native_ui.team_colors import abbr, colors
        tc = colors(team_name)
        bg, fg, text = tc["primary"], tc.get("on_primary") or "#fff", abbr(team_name)
    except Exception:
        bg, fg, text = "#263449", "#fff", str(team_name)[:3].upper()
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    pt = QPainter(pm)
    pt.setRenderHint(QPainter.Antialiasing)
    pt.setBrush(QBrush(plain(bg)))
    pt.setPen(Qt.NoPen)
    pt.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    pt.setPen(plain(fg))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(8, size * 3 // 8))
    pt.setFont(f)
    pt.drawText(pm.rect(), Qt.AlignCenter, text)
    pt.end()
    return QIcon(pm)


def team_disc(team_name, size=30):
    """Club disc (abbr in club colour) as a QLabel, or None."""
    icon = team_disc_icon(team_name, size)
    if icon is None:
        return None
    lab = QLabel()
    lab.setPixmap(icon.pixmap(size, size))
    lab.setToolTip(str(team_name))
    return lab


def initials_disc(name, team_name="", size=30):
    """Initials disc in club colour -- NO portrait. Caleb: portraits
    only on hero/main lists/card grids; reports, tables, bars and
    heatmaps get disc/initials/stripe/chips instead."""
    from PySide6.QtGui import QBrush, QFont, QIcon, QPainter, QPixmap
    # The club's own colours: no look repaints them.
    from native_ui.skin import plain
    from PySide6.QtCore import QRectF
    from .base import initials
    bg, fg = "#263449", "#ffffff"
    if team_name:
        try:
            from native_ui.team_colors import colors
            tc = colors(team_name)
            bg, fg = tc["primary"], tc.get("on_primary") or fg
        except Exception:
            pass
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    pt = QPainter(pm)
    pt.setRenderHint(QPainter.Antialiasing)
    pt.setBrush(QBrush(plain(bg)))
    pt.setPen(Qt.NoPen)
    pt.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    pt.setPen(plain(fg))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(9, size * 2 // 5))
    pt.setFont(f)
    pt.drawText(pm.rect(), Qt.AlignCenter, initials(name))
    pt.end()
    lab = QLabel()
    lab.setPixmap(QIcon(pm).pixmap(size, size))
    lab.setToolTip(str(name or ""))
    return lab


def person_disc(name, team_name="", size=34):
    """Initials disc for a named person (GM, manager) -- never a
    stock portrait pretending to be them."""
    return initials_disc(name, team_name, size)


def _panel_frame(accent):
    frame = QFrame()
    frame.setObjectName("panel")
    frame.setStyleSheet(
        f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 6, 10, 8)
    lay.setSpacing(5)
    return frame, lay


def _panel_head(lay, title, team_name=""):
    head = QHBoxLayout()
    head.setSpacing(7)
    disc = team_disc(team_name, 24)
    if disc is not None:
        head.addWidget(disc)
    lab = QLabel(sentence(title))
    lab.setObjectName("panel-title")
    head.addWidget(lab)
    head.addStretch(1)
    lay.addLayout(head)


def _row_dict(row):
    if isinstance(row, dict):
        return row
    label, value, vmax, right = row[:4]
    return {"label": label, "value": value, "max": vmax, "right": right,
            "colour": row[4] if len(row) > 4 else None}


def _line_up(columns):
    """Labels, bars and figures of a panel's rows start and end together."""
    for widgets in columns:
        for w in widgets:
            w.ensurePolished()
        width = max((w.sizeHint().width() for w in widgets), default=0)
        for w in widgets:
            w.setMinimumWidth(min(width, 260))


def spice_bar_panel(title, rows, accent=TOKENS["accent"], team_name="",
                    note=""):
    """Coloured bars with identity + word pills.

    rows: dicts {label, value, max, right, colour|kind, pill,
    pill_kind, pos, player, team, sub, rank} or legacy tuples
    (label, value, max, right[, colour]). A player row gets his face
    (club colours from `team`); a team row gets the club disc; `pos`
    renders the shared position pill instead of plain text.
    """
    frame, lay = _panel_frame(accent)
    _panel_head(lay, title, team_name)
    labels, figures, pills = [], [], []
    for raw in rows:
        r = _row_dict(raw)
        colour = r.get("colour") or _kind_colour(
            r.get("kind") or r.get("pill_kind"), TOKENS["accent"])
        h = QHBoxLayout()
        h.setSpacing(7)
        if r.get("rank") is not None:
            rk = QLabel(f"#{r['rank']}")
            style_text(rk, colour, 12, 800)
            rk.setMinimumWidth(30)
            h.addWidget(rk)
        player = r.get("player")
        if player is not None:
            # bars/heatmaps are report surfaces: initials, no portrait
            h.addWidget(initials_disc(
                getattr(player, "full_name", r.get("label", "?")),
                r.get("team", ""), 28))
        elif r.get("team"):
            disc = team_disc(r["team"], 26)
            if disc is not None:
                h.addWidget(disc)
        if r.get("pos"):
            h.addWidget(pos_pill(r["pos"]))
        label = QLabel(str(r.get("label", "")))
        style_text(label, "text_soft", 12, 700 if player else 600)
        if r.get("sub"):
            label.setText(f"{_html.escape(str(r.get('label', '')))}  "
                          f"<span style='color:{TOKENS['muted2']}'>"
                          f"{_html.escape(str(r['sub']))}</span>")
        # Fixed label column: variable name lengths made bar starts
        # ragged (Shortlist prospects film).
        label.setMinimumWidth(230 if player else
                              0 if (r.get("pos") or r.get("team"))
                              else 110)
        h.addWidget(label)
        labels.append(label)
        vmax = float(r.get("max") or 0)
        frac = (max(0.0, min(1.0, float(r.get("value") or 0) / vmax))
                if vmax else 0.0)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(frac * 1000))
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setMinimumWidth(50)
        bar.setStyleSheet(
            f"QProgressBar{{background:{TOKENS['surface']};border:none;"
            f"border-radius:3px;}}QProgressBar::chunk{{background:"
            f"{colour};border-radius:3px;}}")
        h.addWidget(bar, 1)
        if r.get("right") not in (None, ""):
            rl = QLabel(str(r["right"]))
            style_text(rl, colour, 12, 800)
            rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(rl)
            figures.append(rl)
        if r.get("pill"):
            pills.append(severity_pill(r["pill"],
                                       r.get("pill_kind") or "neutral"))
            h.addWidget(pills[-1])
        lay.addLayout(h)
    _line_up((labels, figures, pills))
    if note:
        n = QLabel(str(note))
        n.setWordWrap(True)
        style_text(n, "muted", 11)
        lay.addWidget(n)
    lay.addStretch()
    return frame


def identity_header(name, sub="", team_name="", accent=TOKENS["accent"],
                    chips=(), person=False, portrait_player=None):
    """Disc + big name + sub-line + chip row. chips: [(text, kind)].
    Hero surface: portrait_player (a real player object) may show his
    face; otherwise initials/club disc only."""
    frame, lay = _panel_frame(accent)
    row = QHBoxLayout()
    row.setSpacing(10)
    if portrait_player is not None:
        tc = None
        if team_name:
            try:
                from native_ui.team_colors import colors
                tc = colors(team_name)
            except Exception:
                tc = None
        disc = QLabel()
        disc.setPixmap(avatar_icon(portrait_player, tc, 48).pixmap(48, 48))
    else:
        disc = (person_disc(name, team_name, 44) if person
                else team_disc(team_name, 44))
    if disc is not None:
        row.addWidget(disc)
    col = QVBoxLayout()
    col.setSpacing(2)
    nm = QLabel(str(name))
    nm.setWordWrap(True)
    style_text(nm, "text_strong", 17, 900)
    col.addWidget(nm)
    if sub:
        s = QLabel(str(sub))
        s.setWordWrap(True)
        style_text(s, "muted", 12)
        col.addWidget(s)
    row.addLayout(col, 1)
    lay.addLayout(row)
    chip_specs = [(t, k) for t, k in chips if t]
    if chip_specs:
        crow = QHBoxLayout()
        crow.setSpacing(5)
        for text, kind in chip_specs:
            crow.addWidget(severity_pill(text, kind))
        crow.addStretch(1)
        lay.addLayout(crow)
    return frame


def spice_empty(title, body, accent=TOKENS["accent"], team_name="",
                chips=()):
    """Empty-state panel that fills its void: club disc, headline,
    honest why/what-next, and state chips (window, cap, ...)."""
    frame, lay = _panel_frame(accent)
    row = QHBoxLayout()
    row.setSpacing(10)
    disc = team_disc(team_name, 44)
    if disc is not None:
        row.addWidget(disc)
    col = QVBoxLayout()
    col.setSpacing(3)
    t = QLabel(str(title))
    t.setWordWrap(True)
    style_text(t, "text_strong", 15, 800)
    col.addWidget(t)
    b = QLabel(str(body))
    b.setWordWrap(True)
    style_text(b, "muted", 12)
    col.addWidget(b)
    row.addLayout(col, 1)
    lay.addLayout(row)
    chip_specs = [(t2, k) for t2, k in chips if t2]
    if chip_specs:
        crow = QHBoxLayout()
        crow.setSpacing(5)
        for text, kind in chip_specs:
            crow.addWidget(severity_pill(text, kind))
        crow.addStretch(1)
        lay.addLayout(crow)
    lay.addStretch()
    return frame


def style_gauge(bar, colour, share=None):
    """Semantic chunk colour + track for a QProgressBar gauge
    (default Qt/theme blue regardless of what it measures).
    share (0 to 1) fills it."""
    if share is not None:
        bar.setRange(0, 1000)
        bar.setValue(int(share * 1000))
        bar.setMinimumWidth(50)
    bar.setFixedHeight(8)
    bar.setTextVisible(False)
    bar.setStyleSheet(
        f"QProgressBar{{background:{TOKENS['surface']};border:none;"
        f"border-radius:4px;}}QProgressBar::chunk{{background:{colour};"
        "border-radius:4px;}")
    return bar


def gauge_colour(frac, invert=False):
    """good -> warn -> bad as a gauge fills (invert for room/space
    gauges where fuller is better)."""
    f = float(frac or 0)
    if invert:
        f = 1.0 - f
    from native_ui.palette import semantic
    return semantic("bad" if f > 0.97 else "warn" if f > 0.88 else
                    "ok" if f > 0.7 else "good")


# --- QLabel rich-text pills (watch side lineups) ---------------------------

def html_pill(text, bg, fg, neutral=False):
    from native_ui.skin import badge, plain
    bg, fg = ("rgb(%d,%d,%d)" % plain(c).getRgb()[:3]
              for c in badge(bg, fg, neutral))
    return (f"<span style='background:{bg};color:{fg};font-weight:800;'>"
            f"&nbsp;{_html.escape(str(text))}&nbsp;</span>")


def html_pos_pill(pos):
    pos = str(pos or "?").upper()
    bg, fg = POS_PILL.get(pos, ("#263449", "#c7d0e0"))
    return html_pill(pos, bg, fg, neutral=True)


def html_ovr_pill(ovr):
    bg, fg = ovr_pill(ovr)
    return html_pill(str(ovr), bg, fg)


def html_team_chip(team_name):
    """Club-colour abbr block for rich text (stronger than chip_text's
    dark block: primary fill, on-primary text)."""
    if not team_name:
        return ""
    try:
        from native_ui.team_colors import colors
        c = colors(team_name)
        return html_pill(c["abbr"], c["primary"], c["on_primary"])
    except Exception:
        return ""


# --- different table types (Caleb: ranked suggestions, top per screen) ----
# heatmap bars (depth/camp/AHL), timeline (offer-sheet window), KPI card
# grid (manager/finances), standings discs (in spice_bar_panel rows),
# sparklines ONLY from a real series the caller already has.

def _mix(a, b, t):
    try:
        from native_ui.team_colors import mix
        return mix(a, b, t)
    except Exception:
        return b


def heatmap_panel(title, rows, accent=TOKENS["accent"], team_name="",
                  note="", segments=10):
    """Segmented heat bars: filled cells deepen toward the row colour,
    empty cells stay surface -- depth/strength reads at a glance
    unlike a smooth bar. Same row dicts as spice_bar_panel."""
    frame, lay = _panel_frame(accent)
    _panel_head(lay, title, team_name)
    from native_ui.skin import active
    cells_on = active()["badges"] == "colour"
    labels, figures, pills = [], [], []
    for raw in rows:
        r = _row_dict(raw)
        colour = r.get("colour") or _kind_colour(
            r.get("kind") or r.get("pill_kind"), TOKENS["accent"])
        h = QHBoxLayout()
        h.setSpacing(7)
        if r.get("rank") is not None:
            rk = QLabel(f"#{r['rank']}")
            style_text(rk, colour, 12, 800)
            rk.setMinimumWidth(30)
            h.addWidget(rk)
        if r.get("player") is not None:
            h.addWidget(initials_disc(
                getattr(r["player"], "full_name", r.get("label", "?")),
                r.get("team", ""), 26))
        elif r.get("team"):
            disc = team_disc(r["team"], 26)
            if disc is not None:
                h.addWidget(disc)
        if r.get("pos"):
            h.addWidget(pos_pill(r["pos"]))
        label = QLabel(str(r.get("label", "")))
        style_text(label, "text_soft", 12.5, 600)
        if r.get("sub"):
            label.setText(f"{_html.escape(str(r.get('label', '')))}  "
                          f"<span style='color:{TOKENS['muted2']}'>"
                          f"{_html.escape(str(r['sub']))}</span>")
        h.addWidget(label)
        labels.append(label)
        vmax = float(r.get("max") or 0)
        frac = (max(0.0, min(1.0, float(r.get("value") or 0) / vmax))
                if vmax else 0.0)
        if not cells_on:
            h.addWidget(style_gauge(QProgressBar(), colour, frac), 1)
        filled = int(round(frac * segments))
        cells = QHBoxLayout()
        cells.setSpacing(2)
        for i in range(segments if cells_on else 0):
            cell = QFrame()
            cell.setFixedHeight(14)
            cell.setMinimumWidth(7)
            if i < filled:
                bg = _mix(TOKENS["surface"], colour,
                          0.35 + 0.65 * (i + 1) / max(1, filled))
            else:
                bg = TOKENS["surface"]
            cell.setStyleSheet(
                f"background:{bg};border-radius:3px;")
            cells.addWidget(cell, 1)
        if cells_on:
            h.addLayout(cells, 1)
        if r.get("right") not in (None, ""):
            rl = QLabel(str(r["right"]))
            style_text(rl, colour, 12, 800)
            rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(rl)
            figures.append(rl)
        if r.get("pill"):
            pills.append(severity_pill(r["pill"],
                                       r.get("pill_kind") or "neutral"))
            h.addWidget(pills[-1])
        lay.addLayout(h)
    _line_up((labels, figures, pills))
    if note:
        n = QLabel(str(note))
        n.setWordWrap(True)
        style_text(n, "muted", 11)
        lay.addWidget(n)
    lay.addStretch()
    return frame


class _TimelineTrack(QWidget):
    """Horizontal window track: shaded open span, event ticks, today
    marker. Fractions are caller-computed from real dates."""

    def __init__(self, start_frac, end_frac, today_frac, open_now):
        super().__init__()
        self._s, self._e = start_frac, end_frac
        self._t, self._open = today_frac, open_now
        self.setMinimumHeight(34)

    def paintEvent(self, _ev):
        from PySide6.QtGui import QPainter, QPen
        from native_ui.skin import QColor
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, mid = self.width() - 16, 14
        x0 = 8
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TOKENS["surface"]))
        p.drawRoundedRect(x0, mid - 5, w, 10, 5, 5)
        span_col = _kind_colour("good") if self._open else "#64748b"
        p.setBrush(QColor(span_col))
        p.drawRoundedRect(int(x0 + self._s * w), mid - 5,
                          max(6, int((self._e - self._s) * w)), 10, 5, 5)
        for frac in (self._s, self._e):
            p.setBrush(QColor(TOKENS["text_strong"]))
            p.drawEllipse(int(x0 + frac * w) - 4, mid - 4, 8, 8)
        if self._t is not None:
            tx = int(x0 + max(0.0, min(1.0, self._t)) * w)
            p.setPen(QPen(QColor(TOKENS["gold"]), 3))
            p.drawLine(tx, 2, tx, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(TOKENS["gold"]))
            p.drawEllipse(tx - 4, mid - 4, 8, 8)
        p.end()


def timeline_panel(title, start_label, end_label, start_frac, end_frac,
                   today_frac=None, today_label="", open_now=False,
                   accent=TOKENS["accent"], team_name="", chips=()):
    """Window timeline (offer sheets Jul 1 - Dec 1): open span, today
    marker from the real game date, state chips. No invented dates:
    caller passes fractions computed from its own calendar."""
    frame, lay = _panel_frame(accent)
    _panel_head(lay, title, team_name)
    lay.addWidget(_TimelineTrack(start_frac, end_frac, today_frac,
                                 open_now))
    labels = QHBoxLayout()
    for text, align in ((start_label, Qt.AlignLeft),
                        (today_label, Qt.AlignCenter),
                        (end_label, Qt.AlignRight)):
        lab = QLabel(str(text))
        lab.setAlignment(align)
        style_text(lab, "gold" if text == today_label and text
                   else "muted", 11, 700)
        labels.addWidget(lab, 1)
    lay.addLayout(labels)
    chip_specs = [(t, k) for t, k in chips if t]
    if chip_specs:
        crow = QHBoxLayout()
        crow.setSpacing(5)
        for text, kind in chip_specs:
            crow.addWidget(severity_pill(text, kind))
        crow.addStretch(1)
        lay.addLayout(crow)
    return frame


def kpi_card_grid(cards, accent=TOKENS["accent"], columns=3):
    """KPI card grid instead of a KV table. cards: [(label, value,
    sub, kind)] -- kind colours the top border + value."""
    from PySide6.QtWidgets import QGridLayout
    host = QWidget()
    grid = QGridLayout(host)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(8)
    for i, (label, value, sub, kind) in enumerate(cards):
        colour = _kind_colour(kind, accent)
        card = QFrame()
        card.setObjectName("panel")
        card.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {colour}; }}")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 6, 10, 8)
        cl.setSpacing(2)
        lab = QLabel(sentence(label))
        lab.setObjectName("panel-title")
        cl.addWidget(lab)
        val = QLabel(str(value))
        val.setWordWrap(True)
        style_text(val, colour if kind else "text_strong", 20, 900)
        cl.addWidget(val)
        if sub:
            s = QLabel(str(sub))
            s.setWordWrap(True)
            style_text(s, "muted", 11)
            cl.addWidget(s)
        grid.addWidget(card, i // columns, i % columns)
    return host


class _Sparkline(QWidget):
    def __init__(self, values, colour):
        super().__init__()
        self._vals = [float(v) for v in values]
        self._colour = colour
        self.setMinimumHeight(44)

    def paintEvent(self, _ev):
        from PySide6.QtGui import QPainter, QPen, QPolygonF
        from native_ui.skin import QColor
        from PySide6.QtCore import QPointF
        vals = self._vals
        if len(vals) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lo, hi = min(vals), max(vals)
        rng = (hi - lo) or 1.0
        w, h = self.width() - 12, self.height() - 12
        pts = [QPointF(6 + w * i / (len(vals) - 1),
                       6 + h * (1 - (v - lo) / rng))
               for i, v in enumerate(vals)]
        if lo < 0 < hi:  # zero line only when the series crosses it
            zy = 6 + h * (1 - (0 - lo) / rng)
            p.setPen(QPen(QColor(TOKENS["border_strong"]), 1, Qt.DashLine))
            p.drawLine(6, int(zy), 6 + w, int(zy))
        p.setPen(QPen(QColor(self._colour), 2.5))
        p.drawPolyline(QPolygonF(pts))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self._colour))
        p.drawEllipse(pts[-1], 3.5, 3.5)
        p.end()


def sparkline_panel(title, values, labels=(), fmt=str,
                    accent=TOKENS["accent"], team_name="", note="",
                    less_is_better=False):
    """Sparkline from a REAL series (season history, committed-by-year
    from actual contracts). Returns None under 2 points -- never
    invents a trend to fill the panel."""
    vals = [float(v) for v in (values or [])]
    if len(vals) < 2:
        return None
    better = (vals[-1] <= vals[0] if less_is_better
              else vals[-1] >= vals[0])
    colour = _kind_colour("good" if better else "bad")
    frame, lay = _panel_frame(accent)
    _panel_head(lay, title, team_name)
    lay.addWidget(_Sparkline(vals, colour))
    ends = QHBoxLayout()
    first = f"{labels[0]} " if labels else ""
    last = f"{labels[-1]} " if labels else ""
    for text, align in ((f"{first}{fmt(vals[0])}", Qt.AlignLeft),
                        (f"{last}{fmt(vals[-1])}", Qt.AlignRight)):
        lab = QLabel(text)
        lab.setAlignment(align)
        style_text(lab, "muted", 11, 700)
        ends.addWidget(lab, 1)
    lay.addLayout(ends)
    if note:
        n = QLabel(str(note))
        n.setWordWrap(True)
        style_text(n, "muted", 11)
        lay.addWidget(n)
    return frame


def status_chip(text, kind="neutral", tooltip=""):
    """Status chip = severity pill (PASS/BLOCKED/EXPIRING/LOCK...)."""
    return severity_pill(text, kind, tooltip)


def apply_table_spice(table, icon_size=24):
    """Zebra rows + sticky header + disc-sized icons on any table.
    Qt headers already stay pinned while the body scrolls; this makes
    the zebra/icon contract explicit instead of per-screen luck."""
    from PySide6.QtCore import QSize
    table.setAlternatingRowColors(True)
    table.setIconSize(QSize(icon_size, icon_size))
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setHighlightSections(False)
    if table.verticalHeader().defaultSectionSize() < 28:
        table.verticalHeader().setDefaultSectionSize(30)
    return table
