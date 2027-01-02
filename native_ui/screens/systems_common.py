"""Shared helpers for the read-only Systems explainer screens (Phase 6).

Each page documents sim mechanics inline; every number shown is a direct
engine read. These helpers keep the six screens small and consistent.
"""
from PySide6.QtWidgets import QLabel
from native_ui.theme import TOKENS, style_text


#: Qualitative tone -> hex. No teal per UI rules; slate stands in for cool.
TONE_COLORS = {
    "red": TOKENS["danger"],
    "gold": TOKENS["warn2"],
    "green": TOKENS["good"],
    "blue": TOKENS["accent"],
    "slate": TOKENS["muted2"],
    "white": TOKENS["text_strong"],
}


def tone_color(tone):
    """Hex color for a qualitative tone name (red/gold/green/blue/slate).
    Red/green/gold route through the semantic palette so the
    colourblind-safe setting reaches the Systems screens too."""
    t = str(tone or "").lower()
    sem = {"red": "bad", "green": "good", "gold": "warn"}.get(t)
    if sem:
        from native_ui.palette import semantic
        return semantic(sem)
    return TONE_COLORS.get(t, TONE_COLORS["slate"])


def gm_of(game):
    """Game manager whether game IS the manager or wraps it in .game_manager."""
    try:
        return getattr(game, "game_manager", None) or game
    except Exception:
        return game


def _attr(obj, name):
    try:
        return getattr(obj, name, None)
    except Exception:
        return None


def user_team(game):
    gm = gm_of(game)
    return _attr(gm, "user_team") or _attr(game, "user_team")


def league_of(game):
    gm = gm_of(game)
    return _attr(gm, "league") or _attr(game, "league")


def today_of(game):
    gm = gm_of(game)
    return _attr(gm, "current_date") or _attr(game, "current_date")


def player_name(p):
    return str(_attr(p, "full_name") or "?")


def pos_short(p):
    """Short position string, enum-aware (never raw enum repr).

    PlayerPosition values are already short ("C", "LW", "RW", "LD", "RD",
    "D", "G"); str() fallback only for plain-string positions.
    """
    from .base import player_pos
    return player_pos(p)


def heat_band(intensity):
    """(band label, tone) for a rivalry intensity 0-100."""
    try:
        i = float(intensity)
    except (TypeError, ValueError):
        i = 0.0
    if i >= 80:
        return "WHITE HOT", "red"
    if i >= 60:
        return "Heated", "gold"
    if i >= 40:
        return "Simmering", "blue"
    return "Cooling", "slate"


def explainer_label(text):
    """Muted, word-wrapped paragraph for the inline design text."""
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    style_text(lbl, "muted2", 13)
    return lbl


def section_title(text):
    lbl = QLabel(text)
    lbl.setObjectName("section-header")
    return lbl


def no_game_label():
    return explainer_label("No game loaded.")


def clear_layout(layout):
    """Remove all widgets from a layout (used by refresh()).

    Delegates to the shared recursive helper in base (the sweep
    briefly made this call itself)."""
    from .base import clear_layout as _clear
    _clear(layout)


def systems_nav_bar(screen):
    """Nav bar linking the systems screens. Call at top of _build_body."""
    from PySide6.QtWidgets import QHBoxLayout, QPushButton
    from PySide6.QtCore import Qt
    bar = QHBoxLayout()
    bar.setSpacing(8)
    screens = [
        ("Next game", "systems_circumstance"),
        ("Discipline", "systems_discipline"),
        ("Rivalry", "systems_rivalry"),
        ("Deployment", "systems_deployment"),
        ("Condition", "systems_condition"),
    ]
    for label, name in screens:
        btn = QPushButton(label)
        btn.setObjectName("chip-btn")
        btn.setCheckable(True)
        btn.setChecked(type(screen).__module__.endswith(name))
        btn.setCursor(Qt.PointingHandCursor)
        # A click opens the other page; this one keeps its mark.
        btn.toggled.connect(lambda _on, b=btn, mine=btn.isChecked():
                            b.setChecked(mine))
        btn.clicked.connect(
            lambda _=False, n=name: screen.main_window.show_screen(n))
        bar.addWidget(btn)
    bar.addStretch()
    return bar


def add_scroll_content(screen, spacing=12):
    """Build a standard scroll container and return its content layout.

    Creates a QScrollArea (resizable, no frame) with an inner QWidget +
    QVBoxLayout, adds the scroll area to ``screen._layout``, and returns
    the content layout for the caller to populate.
    """
    from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget
    scroll = QScrollArea(screen)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.NoFrame)
    inner = QWidget()
    content = QVBoxLayout(inner)
    content.setSpacing(spacing)
    scroll.setWidget(inner)
    screen._layout.addWidget(scroll)
    return content


def fit_rows(table):
    """As tall as its rows: the page scrolls, not the table."""
    from PySide6.QtCore import Qt
    table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    table.setFixedHeight(
        table.horizontalHeader().sizeHint().height() + 6
        + sum(table.rowHeight(i) for i in range(table.rowCount())))
