"""Puck Dynasty 2K/NHL 14 dark broadcast theme for Qt.

Deep blue accent (#3B82F6), dark backgrounds, condensed type feel.
Applied application-wide via QApplication.setStyleSheet().
"""

# Design tokens (beta7 started, beta8 consolidated): screens import
# TOKENS / style_text instead of re-typing hex. Beta8 collapsed the
# near-duplicate neutrals and semantic shades that had accumulated
# (184 distinct hex -> one name per role; see qa_beta8_ui/REPORT.md).
# Distinct data/chart/category hues keep their own token or stay
# literal where the hue itself encodes the series. Semantic
# good/danger/warn resolve through palette.py in text_style() so the
# colourblind-safe mode reaches migrated labels; direct TOKENS[...]
# reads are static standard-mode values.
TOKENS = {
    # surfaces / structure
    "bg": "#0a0e17", "panel": "#0d1320", "panel_alt": "#111a2c",
    "surface": "#162032", "surface_alt": "#111827",
    "border": "#1e2a44", "border_strong": "#2a3550",
    "selection": "#1e3a5f", "black": "#000000",
    # text
    "text": "#e8edf5", "text_strong": "#ffffff", "text_soft": "#c7d0e0",
    "muted": "#9aa4b8", "muted2": "#8b95ab", "muted_blue": "#9fb0d0",
    "faint": "#6b7488",
    # brand / accent
    "accent": "#3B82F6", "accent_dark": "#2563eb",
    "accent_light": "#93c5fd", "accent_pale": "#dbe4ff",
    "gold": "#e8b34b", "gold2": "#e8b923",
    # semantic (standard-mode values; palette.py owns colourblind)
    "danger": "#ef4444", "danger2": "#e5484d", "danger3": "#f44336",
    "danger_light": "#f87171", "danger_bg": "#3a1d22",
    "good": "#22c55e", "good2": "#4caf50", "good_light": "#4ade80",
    "warn": "#eab308", "warn2": "#f59e0b",
    # category hues (news wire etc.: hue encodes the category)
    "violet": "#a78bfa", "pink": "#f472b6", "orange": "#fb923c",
    "teal": "#0ea5b7",
}


def token(name):
    return TOKENS.get(name, TOKENS["muted"])


# Beta14 lane D (Caleb: "alot of screens seem like theyre in different
# styles still"): one type/spacing/density scale for every screen.
# Screens pick a step instead of inventing a size -- the audit found
# QSS font sizes 10/10.5/11/11.5/12/12.5/13/14/15/16/19/26 and table
# row heights 21/22/23/25/30 across screens that should look alike.
# TYPE steps are the only sanctioned label sizes; hero/display
# numbers (hub, Wrapped cards, tiles) may exceed them deliberately.
TYPE = {
    "caption": 11,     # panel titles, table headers, footnotes
    "small": 12,       # secondary text, dense rows
    "body": 13,        # default UI text (theme base)
    "subtitle": 15,    # card/panel headlines
    "title": 17,       # screen section header (identity band)
    "display": 24,     # tile values / hero numbers
}
SPACE = {"xs": 4, "sm": 6, "md": 8, "lg": 12, "xl": 16}
RADIUS = {"sm": 5, "md": 6, "lg": 8, "pill": 12}
# One table density everywhere: 22px rows, 12.5px cells, 11px headers
# (was per-screen overrides at 12/12.5px and 21-30px rows). Tables
# with in-cell buttons may keep a taller row -- that is a control
# height, not a style choice, and must say so in a comment.
TABLE_ROW_H = 22
TABLE_FONT = 12.5
# Screen frame: BaseScreen margins/spacing, named so dialogs and
# sub-panels can match the screen they sit on.
SCREEN_MARGINS = (14, 8, 14, 8)
SCREEN_SPACING = 7


_SEMANTIC = {"good": "good", "danger": "bad", "warn": "warn"}


def _resolve(tone):
    """Token name -> hex; raw hex / unknown strings pass through."""
    if tone is None:
        return None
    if tone in _SEMANTIC:
        try:
            from native_ui.palette import semantic
            return semantic(_SEMANTIC[tone])
        except Exception:
            pass
    return TOKENS.get(tone, tone)


def text_style(tone=None, size=None, weight=None, italic=False, extra=""):
    """Shared label QSS: color/size/weight/italic + verbatim extra decls.

    Replaces the ~800 inline ``setStyleSheet("color: #...; font-size:
    Npx;")`` copies. ``tone`` is a TOKENS name (semantic names follow
    the colourblind palette) or a raw hex; None leaves the theme color.
    """
    parts = []
    color = _resolve(tone)
    if color:
        parts.append(f"color: {color};")
    if size:
        parts.append(f"font-size: {size:g}px;" if isinstance(size, (int, float))
                     else f"font-size: {size}px;")
    if weight:
        parts.append(f"font-weight: {weight};")
    if italic:
        parts.append("font-style: italic;")
    if extra:
        parts.append(extra)
    return " ".join(parts)


_TEXT_STYLE_CACHE = {}


def style_text(widget, tone=None, size=None, weight=None, italic=False,
               extra=""):
    """Apply text_style() to a widget; returns the widget for chaining.

    Beta9 perf: screens rebuild/restyle thousands of labels per
    refresh. The QSS string is memoised (semantic tones key on the
    resolved palette colour, so a colourblind-mode switch still
    re-resolves) and setStyleSheet is skipped when the widget already
    carries the identical sheet (Qt re-polishes the widget subtree
    on every set, even a no-op one)."""
    resolved = _resolve(tone) if tone in _SEMANTIC else tone
    key = (resolved, size, weight, italic, extra)
    qss = _TEXT_STYLE_CACHE.get(key)
    if qss is None:
        qss = text_style(tone, size, weight, italic, extra)
        if len(_TEXT_STYLE_CACHE) < 4096:
            _TEXT_STYLE_CACHE[key] = qss
    if widget.styleSheet() != qss:
        widget.setStyleSheet(qss)
    return widget


def pill_style(color, size=11, weight=None, padding="1px 8px", radius=8,
               bg=None, border=None):
    """Outlined chip/pill QSS (news tags, status chips)."""
    c = _resolve(color)
    parts = [f"color: {c};", f"border: 1px solid {_resolve(border) or c};",
             f"border-radius: {radius}px;", f"padding: {padding};",
             f"font-size: {size:g}px;"]
    if weight:
        parts.append(f"font-weight: {weight};")
    if bg:
        parts.append(f"background: {_resolve(bg)};")
    return " ".join(parts)


def style_pill(widget, color, **kwargs):
    qss = pill_style(color, **kwargs)
    if widget.styleSheet() != qss:
        widget.setStyleSheet(qss)
    return widget


THEME_QSS = """
/* ===== Puck Dynasty Native Theme ===== */
QMainWindow, QWidget {
    background-color: #0a0e17;
    color: #e8edf5;
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 13px;
}
QWidget#hub-central {
    background-color: #0a0e17;
}
/* Labels must not paint the global widget background -- that was the
   black text-box look on the dashboard hero/tiles (2026-12-24).
   Pills/badges with their own objectName background still win. */
QLabel {
    background: transparent;
}

/* Header bar */
QWidget#topbar {
    background-color: #0d1320;
    border-bottom: 2px solid #3B82F6;
}
QLabel#brand {
    color: #ffffff;
    font-size: 20px;
    font-weight: 900;
    letter-spacing: 2px;
}
QLabel#brand-sub {
    color: #3B82F6;
    font-size: 11px;
    letter-spacing: 4px;
}

/* Only holds other things: no floor of its own */
QWidget#bare { background: transparent; }
/* The page's header: name, search, the day, Continue */
QLabel#page-title {
    color: #ffffff;
    font-size: 19px;
    font-weight: 800;
}
QLabel#day-label {
    color: #c7d0e0;
    font-size: 13px;
    padding: 0px 10px;
}
QLineEdit#jump-box {
    border-radius: 8px;
    padding: 6px 12px;
}
QPushButton#go-btn {
    background-color: #2563eb;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 800;
    padding: 8px 16px;
}
QPushButton#go-btn:hover {
    background-color: #1d4ed8;
}

/* Nav buttons */
QPushButton#nav-btn {
    background: transparent;
    border: none;
    color: #9aa4b8;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 7px 10px;
}
QPushButton#nav-btn:hover {
    color: #ffffff;
    background-color: #162032;
}
QPushButton#nav-btn:checked {
    color: #ffffff;
    background-color: #1a2740;
    border-bottom: 3px solid #3B82F6;
}

/* Primary action buttons (Continue, etc.) */
QPushButton#primary-btn {
    background-color: #2563eb; /* white text 5.17:1 (was #3B82F6, 3.68:1) */
    color: #ffffff;
    border: none;
    border-radius: 6px;
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 0.5px;
    padding: 6px 16px;
}
QPushButton#primary-btn:hover {
    background-color: #1d4ed8;
}
QPushButton#primary-btn:pressed {
    background-color: #1e40af;
}
QPushButton#primary-btn:disabled {
    background-color: #2a3550;
    color: #aab4c8; /* 5.84:1; disabled is WCAG-exempt but stays legible */
}

/* Tile cards */
QFrame#tile {
    background-color: #111827;
    border: 1px solid #1e2a44;
    border-radius: 10px;
}
QFrame#tile:hover {
    border: 1px solid #3B82F6;
}
QLabel#tile-title {
    color: #8b95ab;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 2px;
}
QLabel#tile-value {
    color: #ffffff;
    font-size: 24px;
    font-weight: 900;
}
QLabel#tile-sub {
    color: #9aa4b8;
    font-size: 12px;
}

/* Section headers: title (screen) > subheader (panel) > caption.
   Text is upper-cased by the caller/helper; QSS has no transform. */
QLabel#section-header {
    color: #ffffff;
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 1px;
}
QLabel#section-subheader {
    color: #ffffff;
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 1px;
}
QLabel#caption {
    color: #8b95ab;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.5px;
}
QLabel#muted-note {
    color: #9aa4b8;
    font-size: 12px;
}

/* Tables */
QTableWidget {
    background-color: #0d1320;
    alternate-background-color: #111a2e;
    gridline-color: #0d1320; /* the panel's own: no spreadsheet lines */
    border: none;
    border-radius: 8px;
    selection-background-color: #1e3a5f;
    font-size: 12.5px;
    /* Default cell colour lives on the WIDGET, not ::item: a colour
       on ::item overrides every item's ForegroundRole, which silently
       painted all ramp/form/morale cell colours white (camp grades,
       roster form/morale/health). Widget colour is the default;
       explicit item foregrounds win. */
    color: #e8edf5;
}
QTableWidget::item {
    padding: 2px 6px;
}
QHeaderView::section {
    background-color: #162032;
    color: #8b95ab;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 1px;
    border: none;
    padding: 4px 6px;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #0a0e17;
    width: 12px;
    border: none;
}
QScrollBar::handle:vertical {
    background: #5b6b8c; /* >=3:1 vs track (was #2a3550, 1.58:1) */
    border-radius: 6px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #3B82F6;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* Dialogs */
QDialog {
    background-color: #0d1320;
    border: 1px solid #2a3550;
    border-radius: 12px;
}
QLabel#dialog-title {
    color: #ffffff;
    font-size: 18px;
    font-weight: 800;
}

/* Blocker cards */
QFrame#blocker-card {
    background-color: #162032;
    border: 1px solid #2a3550;
    border-left: 4px solid #ef4444;
    border-radius: 8px;
}
QLabel#blocker-title {
    color: #ffffff;
    font-size: 15px;
    font-weight: 700;
}
QLabel#blocker-detail {
    color: #9aa4b8;
    font-size: 13px;
}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #162032;
    border: 1px solid #2a3550;
    border-radius: 6px;
    color: #ffffff;
    padding: 5px 10px;
    selection-background-color: #3B82F6;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #3B82F6;
}

/* Ticker */
QLabel#ticker {
    color: #8b95ab;
    font-size: 12px;
    background-color: #0d1320;
    border-top: 1px solid #1e2a44;
    padding: 6px;
}

/* ===== Accessibility: visible keyboard focus (2026-12-24 lane 4) =====
   Every interactive control gets a focus ring; before this only text
   inputs showed focus, so Tab navigation was invisible elsewhere.
   Ring #93c5fd is 10.7:1 on the page background. Padding shrinks by
   the border width so focus does not shift layout. */
QPushButton:focus {
    border: 2px solid #93c5fd;
}
QPushButton#nav-btn:focus {
    border: 2px solid #93c5fd;
    padding: 8px 8px;
    color: #ffffff;
}
QPushButton#primary-btn:focus {
    border: 2px solid #ffffff;
    padding: 4px 14px;
}
QTableView::indicator, QListView::indicator, QTreeView::indicator,
QCheckBox::indicator {
    width: 13px; height: 13px; border-radius: 3px;
    border: 1px solid #5b6b8c; background: #0a0e17;
}
QTableView::indicator:checked, QListView::indicator:checked,
QTreeView::indicator:checked, QCheckBox::indicator:checked {
    border-color: #3B82F6; background: #3B82F6;
}
QCheckBox:focus, QRadioButton:focus {
    border: 1px solid #93c5fd;
    border-radius: 4px;
}
QTableWidget:focus, QListWidget:focus, QTreeWidget:focus {
    border: 2px solid #93c5fd;
}
QListWidget, QTreeWidget {
    background-color: #0d1320;
    alternate-background-color: #111a2e;
    border: 1px solid #1e2a44;
    border-radius: 8px;
    selection-background-color: #1e3a5f;
    selection-color: #ffffff;
}
QTableWidget::item:selected, QListWidget::item:selected,
QTreeWidget::item:selected {
    background-color: #1e3a5f;
    color: #ffffff;
}
QTabBar::tab {
    background-color: transparent;
    color: #9aa4b8;
    padding: 7px 4px;
    margin-right: 18px;
    border: none;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected {
    color: #ffffff;
    border-bottom: 2px solid #3B82F6;
}
QTabBar::tab:focus {
    color: #93c5fd;
    border-bottom: 2px solid #93c5fd;
}
QSlider::handle:horizontal:focus {
    border: 2px solid #93c5fd;
}
QScrollBar:horizontal {
    background: #0a0e17;
    height: 12px;
    border: none;
}
QScrollBar::handle:horizontal {
    background: #5b6b8c;
    border-radius: 6px;
    min-width: 30px;
}
QScrollBar::handle:horizontal:hover {
    background: #3B82F6;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
/* ===== Density / identity pass (2026-12-24 lane 1): EHM one-glance.
   Plain buttons, text browsers, group boxes, progress bars were
   unstyled Qt defaults (the "ugly plain text" class). Style once,
   class-wide. Focus rings above (lane 4) still win on :focus. */
QTabWidget::pane {
    border: 1px solid #1e2a44; border-radius: 6px;
    background: #0d1320; top: -1px;
}
QTabBar::tab { font-size: 13px; font-weight: 700; }
QTabBar::tab:hover:!selected { color: #e8edf5; }
QPushButton {
    background: #162032; color: #e8edf5;
    border: 1px solid #2a3550; border-radius: 5px;
    font-size: 12.5px; font-weight: 600; padding: 5px 12px;
}
QPushButton:hover { background: #1e2c47; border-color: #3B82F6; }
QPushButton:pressed { background: #24365a; }
QPushButton:checked { background: #1e3a5f; color: #ffffff; border-color: #3B82F6; }
QPushButton:disabled { color: #55617a; background: #101827; }
QTextEdit, QTextBrowser {
    background: #0d1320; border: 1px solid #1e2a44;
    border-radius: 6px; color: #e8edf5;
}
QListWidget::item { padding: 4px 8px; border-bottom: 1px solid #141e33; }
QListWidget::item:hover { background: #162032; }
QGroupBox {
    background: #0d1320; border: 1px solid #1e2a44; border-radius: 6px;
    margin-top: 0px; padding: 28px 6px 6px 6px;
    font-size: 13px; font-weight: 800; color: #e8edf5;
}
QGroupBox::title { subcontrol-origin: padding; subcontrol-position: top left;
    left: 10px; top: 8px; padding: 0; }
QGroupBox[untitled="true"] { padding-top: 6px; }
/* A plain holder inside a card shows the card, not a strip of page. */
QGroupBox .QWidget, QFrame#panel .QWidget, QFrame#tile .QWidget,
QCheckBox, QRadioButton, QSlider { background: transparent; }
QProgressBar { background: #141e33; border: none; border-radius: 3px; height: 6px; }
QProgressBar::chunk { background: #f1f5f9; border-radius: 3px; } /* white ok-ramp default: unstyled bars never read light blue */
QCheckBox, QRadioButton { spacing: 6px; color: #c7d0e0; }
QComboBox::drop-down { border: none; width: 18px; }
QToolTip { background: #162032; color: #e8edf5;
    border: 1px solid #2a3550; padding: 4px 8px; font-size: 12px; }
QMenu { background: #111a2e; border: 1px solid #2a3550; padding: 4px; }
QMenu::item { padding: 5px 22px 5px 10px; border-radius: 4px; }
QMenu::item:selected { background: #1e3a5f; color: #ffffff; }
QMenu::item:disabled { color: #55617a; }
QSplitter::handle { background: #1e2a44; width: 3px; height: 3px; }
QFrame#identity-band { background: #0d1320; border: 1px solid #1e2a44; border-radius: 6px; }
QLabel#identity-context { color: #9aa4b8; font-size: 12px; font-weight: 600; }
/* Beta14 lane D shared button kinds. chip-btn replaces the per-screen
   pill QSS copies (radius 12 vs 14, padding 3x10 vs 6x14, 12 vs 13px);
   checkable + :checked carries the selected state, no stylesheet swap. */
QPushButton#chip-btn {
    background: #111a2c; color: #9fb0d0;
    border: 1px solid #2a3550; border-radius: 12px;
    font-size: 12.5px; font-weight: 600; padding: 4px 12px;
}
QPushButton#chip-btn:hover { border-color: #3B82F6; color: #dbe4ff; }
QPushButton#chip-btn:checked {
    background: #2563eb; color: #ffffff; border-color: #3B82F6;
    font-weight: 700;
}
QPushButton#chip-btn:disabled { color: #55617a; background: #101827; }
QPushButton#danger-btn {
    background: #3a1d22; color: #f87171;
    border: 1px solid #ef4444; border-radius: 5px;
    font-size: 12.5px; font-weight: 700; padding: 5px 12px;
}
QPushButton#danger-btn:hover { background: #4a232a; color: #ffffff; }
QPushButton#danger-btn:disabled { color: #55617a; background: #101827;
    border-color: #2a3550; }
QPushButton#link-btn {
    background: transparent; border: none; color: #93c5fd;
    font-size: 12.5px; font-weight: 700; padding: 2px 4px;
    text-align: left;
}
QPushButton#link-btn:hover { color: #ffffff; text-decoration: underline; }
QPushButton#link-btn:disabled { color: #55617a; }
/* Id rules outrank the plain QPushButton:focus ring, so each needs its own. */
QPushButton#chip-btn:focus { border: 2px solid #93c5fd; padding: 3px 11px; }
QPushButton#danger-btn:focus { border: 2px solid #ffffff; padding: 4px 11px; }
QPushButton#link-btn:focus { border: 2px solid #93c5fd; padding: 0px 2px; }
QFrame#panel { background: #0d1320; border: 1px solid #1e2a44; border-radius: 6px; }
QLabel#panel-title { color: #e8edf5; font-size: 14px; font-weight: 800; }
QLabel#panel-row { color: #c7d0e0; font-size: 12.5px; }
QLabel#panel-row-b { color: #ffffff; font-size: 12.5px; font-weight: 700; }

"""


def theme_qss(scale: float = 1.0) -> str:
    """Theme QSS at a UI scale (1.0 / 1.25 / 1.5 ...).

    Scales font-size and padding px values so text and touch targets
    grow together (font-only growth clips in fixed-padding controls).
    Borders/radii/scrollbar widths stay put. Clamped to 0.8-2.0.
    The main window applies it with the user's scale.
    """
    import re
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        scale = 1.0
    scale = max(0.8, min(2.0, scale))
    qss = THEME_QSS
    try:
        from native_ui.palette import colour_vision_mode, semantic
        if colour_vision_mode() != "Standard":
            # Semantic red/green in the base theme (blocker accent)
            # follows the colourblind-safe palette.
            qss = qss.replace("#ef4444", semantic("bad"))
            qss = qss.replace("#22c55e", semantic("good"))
    except Exception:
        pass
    if abs(scale - 1.0) < 1e-9:
        return qss

    def _scale_decl(m):
        prop, values = m.group(1), m.group(2)
        scaled = re.sub(
            r"(\d+(?:\.\d+)?)px",
            lambda v: f"{max(1, round(float(v.group(1)) * scale))}px",
            values)
        return f"{prop}:{scaled};"

    return re.sub(r"(font-size|padding)\s*:([^;]+);", _scale_decl,
                  qss)


# Every screen imports this module, so from here on whatever a screen
# writes in the house palette is drawn in the look being used.
from native_ui.skin import install as _install_look  # noqa: E402
_install_look()
