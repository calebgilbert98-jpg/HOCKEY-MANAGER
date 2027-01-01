"""Settings screen: schema-driven, fully writable -- web parity.

Replicates web_ui/screens/settings.py:
- 5 tabs: Game Results, Interface, Simulation, Notifications, Career
- Field schema drives widget types: bool/emailbool -> switch buttons,
  select -> dropdowns, multiselect -> multi-select lists, with hints
- Every setting writable; each change saves immediately with
  "Saving.../Saved" transient feedback
- Writes are validated, persisted to settings.json, then read back and
  verified (write only counts if the game's loader returns the new value)
- Game Day card: watch-mode segmented control (Watch games / Quick sim all)

Settings backend: settings_store.load_settings (defaults + merge
extracted verbatim from the Tk settings_window in structural pass5
lane D; settings_window re-exports it for legacy callers) persisted
to the same settings.json the desktop reads. No Tk module is
imported by this screen. settings.json remains the single source of
truth shared with the desktop game.
"""
import copy
import json
import logging
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTabWidget,
    QFrame, QComboBox, QListWidget, QLineEdit, QButtonGroup, QScrollArea,
    QAbstractItemView, QMessageBox,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt, QTimer

import settings_store

from .base import BaseScreen, clear_layout
from native_ui.wording import sentence
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ----------------------------------------------------------------------
# Field schema (mirrors web_ui/screens/settings.py _FIELDS / _TAB_TITLES)
# widget: "bool" | "emailbool" | "select" | "text" | "multiselect"
# ----------------------------------------------------------------------
_TAB_TITLES = {
    "game_results": "Game Results",
    "ui_preferences": "Interface",
    "simulation": "Simulation",
    "notifications": "Sound",
    "career": "Career",
}

_FIELDS = {
    "game_results": [
        ("Show only my team's games by default", "show_user_team_only",
         "bool", None, "Schedule screen opens on My Team / League."),
        ("Maximum games to display", "max_games_display", "select",
         ["25", "50", "100", "200", "All"], "Recommended: 50 for performance"),
        ("Maximum news items to display", "max_news_display", "select",
         ["5", "10", "20", "50", "All"], ""),
    ],
    "ui_preferences": [
        ("Interface scale", "ui_scale", "select",
         ["100%", "125%", "150%"],
         "Text and control size (accessibility). Applies immediately; "
         "fixed panels resize on next visit."),
        ("Remember window positions and sizes", "remember_window_positions",
         "bool", None, ""),
        ("Show composite ratings on player cards",
         "show_composite_ratings", "bool", None,
         "Off by default. Display only: shows scout-belief composite "
         "bars on the player profile. Changes nothing in the sim, "
         "AI, or scouting."),
        ("Colour vision", "colour_vision", "select",
         ["Standard", "Colourblind-safe"],
         "Colourblind-safe swaps red/green good/bad colours for a "
         "blue-green vs vermillion palette (Okabe-Ito) that stays "
         "separable with red-green colour blindness. Applies "
         "immediately; screens repaint on next visit."),
    ],
    "simulation": [
        ("Auto-continue through non-game days", "auto_continue_non_game_days",
         "bool", None, "Drives the hub Continue flow."),
        ("Always show daily results window", "always_show_daily_results",
         "bool", None, "Show the daily results after each advance."),
        ("Use visual game viewer for my team's games", "use_game_viewer",
         "bool", None, ""),
        # Draft class quality is not a mid-career setting: changing
        # it would inflate/deflate future prospects' attributes in a
        # running career (no attribute editing, Caleb 2026-12-30).
        ("Scoring rate (new careers)", "scoring_rate", "slider", None,
         "League scoring environment for new careers. A running "
         "career keeps its own league rule (set at creation, saved "
         "with the game; MP host governs)."),
    ],
    "notifications": [
        ("Sound effects", "enable_sounds", "bool", None,
         "Goal horn, crowd and confirm cues in Watch, draft and "
         "awards. Off = fully silent."),
        ("Sound volume", "sound_volume", "select",
         ["Low", "Medium", "High"], ""),
    ],
    "career": [
        ("Board can sack the GM (job is on the line)", "gm_can_be_sacked",
         "bool", None,
         "If off, your job is safe no matter what -- board confidence "
         "still affects budgets and morale."),
    ],
}


# ----------------------------------------------------------------------
# Game days: simulate the club's own games, watch them, or ask each time
# ----------------------------------------------------------------------
WATCH_MODES = ("watch", "ask", "quick")


def get_watch_mode():
    """'watch', 'ask' or 'quick'. Continue reads this on a game day."""
    return get_setting("simulation", "user_game_mode", "ask")


def set_watch_mode(mode, game=None):
    """Save the choice, and tell a career that is already open."""
    ok, message = set_setting("simulation", "user_game_mode", mode)
    settings = getattr(game, "user_settings", None)
    if ok and isinstance(settings, dict):
        settings.setdefault("simulation", {})["user_game_mode"] = mode
    return ok, message


# ----------------------------------------------------------------------
# Settings backend: the game's own loader when available, local mirror
# of the same defaults otherwise. settings.json stays shared.
# ----------------------------------------------------------------------

def _settings_dir():
    """Directory holding settings.json: user_data_dir() (outside the
    install folder when frozen -- lane K; the __file__-relative path
    landed in _internal and updates deleted it)."""
    import user_paths
    return user_paths.user_data_dir()


def _local_defaults():
    """Mirror of settings_window.default_settings (used only when
    settings_window itself can't be imported).

    NOTE: includes 'auto_fit_ui': False even though mainline's
    default_settings() omits that key. Mainline's SettingsWindow manages
    auto_fit_ui (writes it on save, reads it with a False fallback), so
    the merge must not silently drop a managed field -- otherwise a
    written True would read back as None on the next load.
    """
    return {
        'game_results': {
            'show_user_team_only': True,
            'default_leagues': ['National Hockey League'],
            'max_games_display': '50',
            'max_news_display': '10',
            'default_news_categories': ['Team News', 'League News',
                                        'Trades', 'Injuries'],
        },
        'ui_preferences': {
            'theme': 'Dark (Current)',
            'font_size': 'Default',
            'auto_fit_ui': False,
            'auto_close_settings': False,
            'remember_window_positions': True,
            'show_composite_ratings': False,
            'ui_scale': '100%',
            'colour_vision': 'Standard',
        },
        'simulation': {
            'simulation_speed': 'Fast (Current)',
            'auto_continue_non_game_days': False,
            'always_show_daily_results': True,
            'user_game_mode': 'ask',
            'use_game_viewer': False,
            'game_viewer_mode': 'Full Game',
            'draft_class_quality': 'Normal',
            'scoring_rate': 1.0,
            'scoring_level': 'Low (Current)',
        },
        'notifications': {
            'email_notifications': {
                'Trade Offers': True,
                'Contract Expiring Soon': True,
                'Injury Reports': True,
                'Player Milestones': False,
                'League News': False,
                'Draft Updates': True,
            },
            'enable_sounds': True,
            'sound_volume': 'Medium',
        },
        'career': {
            'gm_can_be_sacked': True,
        },
    }


def _local_merge(defaults, loaded):
    for key, value in loaded.items():
        if key in defaults:
            if isinstance(value, dict) and isinstance(defaults[key], dict):
                _local_merge(defaults[key], value)
            else:
                defaults[key] = value


def _loader():
    """Return (load_settings_fn, settings_path) from settings_store
    (Tk-free extraction of settings_window's loader); local mirror
    only if that import somehow fails. Never raises."""
    try:
        store = importlib.import_module("settings_store")
        import user_paths
        path = user_paths.settings_path()
        return store.load_settings, path
    except Exception:
        path = os.path.join(_settings_dir(), "settings.json")

        def _load(p=None):
            settings = _local_defaults()
            try:
                with open(p or path, "r") as f:
                    _local_merge(settings, json.load(f))
            except Exception:
                pass
            return settings

        return _load, path


_cache = (None, None)        # (what file, when it changed), its settings


def _read_settings():
    """The settings in use. The file is only read again once it changed;
    callers get their own copy."""
    global _cache
    loader, path = _loader()
    try:
        st = os.stat(path)
        seen = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        seen = None
    if seen is None or _cache[0] != seen:
        _cache = (seen, _read_settings_file(loader, path))
    return copy.deepcopy(_cache[1])


def _read_settings_file(loader, path):
    try:
        settings = loader() or {}
    except Exception:
        settings = {}
    # the store merge drops keys its defaults don't know
    # (scoring_rate); overlay the raw file's simulation scoring keys
    # so the slider value round-trips.
    try:
        with open(path, "r") as f:
            raw = json.load(f)
        sim = (raw or {}).get("simulation") or {}
        for k in ("scoring_rate", "scoring_level"):
            if sim.get(k) is not None:
                settings.setdefault("simulation", {})[k] = sim[k]
        ui = (raw or {}).get("ui_preferences") or {}
        for k in ("ui_scale", "colour_vision",
                  "show_composite_ratings"):
            if ui.get(k) is not None:
                settings.setdefault("ui_preferences", {})[k] = ui[k]
        notif = (raw or {}).get("notifications") or {}
        for k in ("enable_sounds", "sound_volume"):
            if notif.get(k) is not None:
                settings.setdefault("notifications", {})[k] = notif[k]
    except Exception:
        pass
    return settings


def _defaults():
    """Factory defaults (settings_store.default_settings, verbatim
    extraction of settings_window's). Local mirror only on import
    failure. Used by Reset to Defaults.
    """
    try:
        store = importlib.import_module("settings_store")
        d = store.default_settings()
    except Exception:
        d = _local_defaults()
    # Effective factory defaults: mainline's SettingsWindow reads
    # auto_fit_ui with a False fallback -- it has no entry in
    # default_settings() -- so bake it in. Every field this screen
    # manages must have exactly one factory default.
    d.setdefault("ui_preferences", {}).setdefault("auto_fit_ui", False)
    d.setdefault("ui_preferences", {}).setdefault("ui_scale", "100%")
    d.setdefault("ui_preferences", {}).setdefault(
        "colour_vision", "Standard")
    d.setdefault("ui_preferences", {}).setdefault(
        "show_composite_ratings", False)
    d.setdefault("notifications", {}).setdefault("enable_sounds", True)
    d.setdefault("notifications", {}).setdefault(
        "sound_volume", "Medium")
    d.setdefault("simulation", {}).setdefault("scoring_rate", 1.0)
    return d


def reset_to_defaults():
    """Reset every setting the screen manages to its factory default.

    Mainline parity (settings_window._reset_to_defaults): defaults come
    from factory defaults, NOT the last-saved file. Writes happen in one
    pass over the raw settings.json so keys this screen does not manage
    are preserved untouched; nothing outside the settings store is
    touched (no save-game data, no career state). Every managed field is
    validated on write and the whole result is verified by reading back
    through the game's own loader -- the reset only counts if the loader
    returns the new values.

    Returns (ok, failures) -- failures is a list of (tab, key, error).
    """
    defaults = _defaults()
    _, path = _loader()  # verification reads back through _read_settings()
    try:
        with open(path, "r") as f:
            settings = json.load(f)
        if not isinstance(settings, dict):
            settings = {}
    except Exception:
        settings = {}
    failures = []
    for tab, fields in _FIELDS.items():
        sec = settings.get(tab)
        if not isinstance(sec, dict):
            sec = settings[tab] = {}
        for _label, key, _widget, _options, _hint in fields:
            value = _field_value(tab, key, defaults)
            ok, coerced, err = _validate(tab, key, value)
            if not ok:
                failures.append((tab, key, err))
                continue
            if key.startswith("email_"):
                emails = sec.get("email_notifications")
                if not isinstance(emails, dict):
                    emails = sec["email_notifications"] = {}
                emails[key[len("email_"):]] = coerced
            else:
                sec[key] = coerced
    global _cache
    _cache = (None, None)
    try:
        settings_store.write_settings(settings, path)
    except Exception as e:
        return False, [("", "", f"could not save settings.json: {e}")]
    # Verify VALUES through the game's loader, not just keys on disk.
    reloaded = _read_settings()
    for tab, fields in _FIELDS.items():
        for _label, key, _widget, _options, _hint in fields:
            back = _field_value(tab, key, reloaded)
            want = _field_value(tab, key, defaults)
            if back != want:
                failures.append(
                    (tab, key, f"write did not stick: read back {back!r}, "
                               f"expected {want!r}"))
    return (len(failures) == 0), failures


def _field_value(tab, key, settings):
    sec = settings.get(tab, {}) if isinstance(settings, dict) else {}
    if key.startswith("email_"):
        emails = (sec.get("email_notifications", {}) or {})
        return bool(emails.get(key[len("email_"):], False))
    if key == "scoring_rate" and sec.get(key) is None:
        try:
            from scoring_balance import resolve_scoring_rate
            return resolve_scoring_rate(settings)
        except Exception:
            return 1.0
    return sec.get(key)


def _validate(tab, key, value):
    """Mirror of web's _validate. Returns (ok, coerced, error)."""
    if (tab, key) == ("simulation", "user_game_mode"):
        # Has a control of its own, not a row in _FIELDS.
        return value in WATCH_MODES, value, "unknown game-day mode"
    fields = {f[1]: f for f in _FIELDS.get(tab, [])}
    if key not in fields:
        return False, None, f"unknown setting {tab}.{key}"
    label, _k, widget, options, _hint = fields[key]
    if widget in ("bool", "emailbool"):
        if isinstance(value, bool):
            return True, value, ""
        if isinstance(value, str) and value.lower() in ("true", "1", "on"):
            return True, True, ""
        if isinstance(value, str) and value.lower() in ("false", "0", "off"):
            return True, False, ""
        return False, None, f"{label}: expected true/false"
    if widget == "select":
        v = str(value)
        if options and v not in options:
            return False, None, (f"{label}: {v!r} not one of "
                                 f"{', '.join(options)}")
        return True, v, ""
    if widget == "multiselect":
        if not isinstance(value, list):
            return False, None, f"{label}: expected a list"
        vals = [str(x) for x in value]
        bad = [x for x in vals if x not in (options or [])]
        if bad:
            return False, None, f"{label}: invalid choices {bad}"
        return True, vals, ""
    if widget == "slider":
        try:
            from scoring_balance import normalize_scoring_rate
            return True, normalize_scoring_rate(value), ""
        except Exception:
            return False, None, f"{label}: expected a scoring rate"
    if widget == "text":
        return True, str(value), ""
    return False, None, f"{label}: unsupported widget {widget}"


def get_ui_scale():
    """Interface scale factor (1.0/1.25/1.5) from settings.json."""
    try:
        v = str(get_setting("ui_preferences", "ui_scale", "100%") or "100%")
        return max(0.8, min(2.0, float(v.rstrip("%")) / 100.0))
    except Exception:
        return 1.0


def get_show_composite_ratings():
    """Display-only composite toggle (default hidden). The ONLY
    reader is the player-profile panel; no sim/AI/scouting code
    may consult this (guard: test_composites_toggle_display_only)."""
    return get_setting("ui_preferences", "show_composite_ratings",
                       False) is True


def get_setting(tab, key, default=None):
    """Read one setting for a consumer screen (schedule/news/main
    window). Settings that only persisted and were never read were
    dead options; consumers go through here."""
    try:
        v = _field_value(tab, key, _read_settings())
        return default if v is None else v
    except Exception:
        return default


def set_setting(tab, key, value):
    """Write one setting: validate, persist to settings.json, read back
    through the loader and verify the value stuck. Returns (ok, message)."""
    ok, coerced, err = _validate(tab, key, value)
    if not ok:
        return False, err
    loader, path = _loader()
    try:
        settings = loader() or {}
    except Exception as e:
        return False, f"could not load settings: {e}"
    # The loader drops keys it has no default for (interface size, colour
    # vision), so keep everything the file already holds.
    try:
        with open(path, encoding="utf-8") as f:
            on_disk = json.load(f)
        for group, values in on_disk.items():
            if isinstance(values, dict):
                mine = settings.setdefault(group, {})
                if isinstance(mine, dict):
                    for k, v in values.items():
                        mine.setdefault(k, v)
            else:
                settings.setdefault(group, values)
    except FileNotFoundError:
        logging.getLogger(__name__).debug("first settings file")
    except (OSError, ValueError, AttributeError):
        logging.getLogger(__name__).exception(
            "could not read the current settings file")
    settings.setdefault(tab, {})
    if key.startswith("email_"):
        settings[tab].setdefault("email_notifications", {})
        settings[tab]["email_notifications"][key[len("email_"):]] = coerced
    else:
        settings[tab][key] = coerced
    global _cache
    _cache = (None, None)
    try:
        settings_store.write_settings(settings, path)
    except Exception as e:
        return False, f"could not save settings.json: {e}"
    try:
        reloaded = _read_settings()
        back = _field_value(tab, key, reloaded)
        if back != coerced:
            return False, (f"write did not stick: read back {back!r}, "
                           f"expected {coerced!r}")
    except Exception as e:
        return False, f"read-back failed: {e}"
    return True, "saved"


# ----------------------------------------------------------------------
# Screen
# ----------------------------------------------------------------------

class SettingsScreen(BaseScreen):
    title = "Settings"

    def _build_body(self):
        note = QLabel("Changes save to settings.json -- the same file the "
                      "desktop game reads.")
        style_text(note, "muted", 12)
        self._layout.addWidget(note)

        self._tabs = QTabWidget()
        self._tab_layouts = {}  # tab_id -> QVBoxLayout holding the fields
        for tab_id, tab_title in _TAB_TITLES.items():
            page, layout = self._make_tab_page(tab_id)
            self._tabs.addTab(page, tab_title)
            self._tab_layouts[tab_id] = layout
        self._layout.addWidget(self._tabs, 1)

        # --- Game Day card: watch-mode segmented control (web parity) ---
        gd = QFrame()
        gd.setObjectName("tile")
        gl = QVBoxLayout(gd)
        gl.addWidget(self._section_label("Game day"))
        row = QHBoxLayout()
        lab = QLabel("How to handle games")
        style_text(lab, None, None, 700)
        hint = QLabel("On your own game days, Continue opens the game to "
                      "watch, plays it at once, or asks you which.")
        hint.setWordWrap(True)
        style_text(hint, "muted", 12)
        lab_col = QVBoxLayout()
        lab_col.addWidget(lab)
        lab_col.addWidget(hint)
        row.addLayout(lab_col, 1)

        seg = QHBoxLayout()
        seg.setSpacing(0)
        self._watch_group = QButtonGroup(self)
        self._watch_group.setExclusive(True)
        self._watch_btn = QPushButton("Watch games")
        self._ask_btn = QPushButton("Ask each time")
        self._quick_btn = QPushButton("Quick sim all")
        self._watch_btns = dict(zip(WATCH_MODES, (
            self._watch_btn, self._ask_btn, self._quick_btn)))
        for i, btn in enumerate(self._watch_btns.values()):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { padding: 10px 22px; border: none; "
                f"background-color: {TOKENS['surface']}; color: {TOKENS['muted']}; "
                "font-weight: 800; font-size: 13px; }"
                f"QPushButton:checked {{ background-color: {TOKENS['accent']}; "
                f"color: {TOKENS['text_strong']}; }}"
                f"QPushButton:hover {{ color: {TOKENS['text_strong']}; }}")
            self._watch_group.addButton(btn, i)
            seg.addWidget(btn)
        for mode, btn in self._watch_btns.items():
            btn.toggled.connect(lambda checked, mode=mode:
                                checked and self._set_watch(mode))
        row.addLayout(seg)
        gl.addLayout(row)
        self._layout.addWidget(gd)

        # --- World detail card (lane D prompt 4): per-league detail
        # level, changeable mid-career. Writes gm.sim_detail live --
        # the exact dict _league_sim_detail reads on the next sim day --
        # and the career save persists it (save_load_system). Labels
        # carry the measured estimated speed (sim_detail_levels).
        wd = QFrame()
        wd.setObjectName("tile")
        wl = QVBoxLayout(wd)
        wl.addWidget(self._section_label("WORLD DETAIL — DETAIL VS SPEED"))
        self._detail_note = QLabel("")
        self._detail_note.setWordWrap(True)
        style_text(self._detail_note, "muted", 12)
        wl.addWidget(self._detail_note)
        self._detail_rows = QVBoxLayout()
        wl.addLayout(self._detail_rows)
        self._detail_combos = {}
        # Lives inside the Simulation tab (inserted by refresh), where
        # a player looking for detail/speed would actually look -- not
        # below the tab strip where it needed a scroll to discover.
        self._detail_card = wd

        # --- footer: Reset to Defaults (mainline parity) + save feedback ---
        footer = QHBoxLayout()
        self._reset_btn = QPushButton("Reset to Defaults")
        self._reset_btn.setCursor(Qt.PointingHandCursor)
        self._reset_btn.setStyleSheet(
            f"QPushButton {{ padding: 10px 18px; border: 1px solid {TOKENS['border_strong']}; "
            f"border-radius: 6px; background-color: {TOKENS['surface']}; color: {TOKENS['text_soft']}; "
            "font-weight: 800; font-size: 13px; }"
            f"QPushButton:hover {{ border-color: {TOKENS['accent']}; color: {TOKENS['text_strong']}; }}")
        self._reset_btn.clicked.connect(self._on_reset_clicked)
        footer.addWidget(self._reset_btn)
        footer.addStretch(1)

        # --- transient save feedback (web #settings-save-state parity) ---
        self._save_state = QLabel("")
        style_text(self._save_state, "muted", 12)
        footer.addWidget(self._save_state)
        self._layout.addLayout(footer)
        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(
            lambda: self._save_state.setText(""))

        self.refresh()

    def _section_label(self, text):
        lab = QLabel(text)
        lab.setObjectName("section-header")
        return lab

    def _make_tab_page(self, tab_id):
        outer = QWidget()
        outer_layout = QVBoxLayout(outer)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(14)
        outer_layout.addWidget(scroll)
        scroll.setWidget(inner)
        return outer, layout

    def _clear_tab(self, tab_id):
        layout = self._tab_layouts[tab_id]
        clear_layout(layout)

    def refresh(self):
        """Rebuild every tab from the loader (fresh values on navigation)."""
        settings = _read_settings()
        # Detach the world-detail card before clearing its tab, or
        # clear_layout would delete it (it is re-inserted below).
        card = getattr(self, "_detail_card", None)
        if card is not None and card.parent() is not None:
            sim_layout = self._tab_layouts.get("simulation")
            if sim_layout is not None:
                sim_layout.removeWidget(card)
            card.hide()  # film-review: visible orphan becomes white top-level window
            card.setParent(None)
        for tab_id, _title in _TAB_TITLES.items():
            self._clear_tab(tab_id)
            layout = self._tab_layouts[tab_id]
            for label, key, widget, options, hint in _FIELDS.get(tab_id, []):
                value = _field_value(tab_id, key, settings)
                layout.addWidget(
                    self._make_field_row(tab_id, label, key, widget,
                                         options, hint, value))
            if tab_id == "simulation" and card is not None:
                layout.addWidget(card)
            # Fill the rest of the tab with current-setup + context
            # (tabs have 1-5 fields; the rest was a void).
            layout.addWidget(self._tab_fill(tab_id, settings), 1)
        # sync watch-mode buttons without firing toggles
        for btn in self._watch_btns.values():
            btn.blockSignals(True)
        self._watch_btns.get(get_watch_mode(), self._ask_btn).setChecked(True)
        for btn in self._watch_btns.values():
            btn.blockSignals(False)
        self._refresh_world_detail()


    def _dense_panel(self, title, rows, accent):
        from .base import make_panel, user_team
        return make_panel(title, rows, accent, team=user_team(self.game))

    def _tab_fill(self, tab_id, settings):
        from PySide6.QtWidgets import QGridLayout
        from .base import (club_snapshot_rows, team_accent,
                           top_player_rows)
        accent = team_accent(self.game)
        gm = getattr(self.game, "game_manager", None) or self.game
        team = getattr(gm, "user_team", None) or getattr(
            self.game, "user_team", None)
        league = getattr(gm, "league", None) or getattr(
            self.game, "league", None)
        current = []
        for label, key, _w, _o, _h in _FIELDS.get(tab_id, []):
            v = _field_value(tab_id, key, settings)
            current.append((label, "On" if v is True else
                            "Off" if v is False else str(v)))
        try:
            from native_ui import updater as _upd
            _build = _upd.current_build()
            _build_label = (f"{_upd.current_version()} "
                            f"({str(_build.get('commit') or 'dev')[:12]})")
        except Exception:
            _build_label = "unknown"
        current += [("Build", _build_label),
                    ("Saved to", "settings.json"),
                    ("Applies", "immediately"),
                    ("Reset", "footer button below"),
                    ("Game day mode", get_watch_mode()),
                    ("Interface scale",
                     f"{get_ui_scale():.0%}"),
                    ("Sound", "On" if _field_value(
                        "notifications", "enable_sounds", settings)
                     else "Off"),
                    ("GM can be sacked", "Yes" if _field_value(
                        "career", "gm_can_be_sacked", settings) else "No")]
        if tab_id == "game_results":
            sched = list(getattr(league, "schedule", []) or [])
            results = list(getattr(gm, "game_results", []) or [])
            right_title = "Your season so far"
            right = [("Games scheduled", str(len(sched))),
                     ("Results played", str(len(results))),
                     ("Your club", getattr(team, "team_name", "—")),
                     ("Record", f"{getattr(team, 'wins', 0) or 0}-"
                      f"{getattr(team, 'losses', 0) or 0}-"
                      f"{getattr(team, 'ot_losses', 0) or 0}"),
                     ("Date", str(getattr(gm, "current_date", "—"))[:10]),
                     ("Schedule screen", "My Team / League toggle"),
                     ("News feed", "capped by setting above"),
                     ("Box scores", "from any result"),
                     ("Replay", "completed games"),
                     ("Shot charts", "stored per game")]
        elif tab_id == "ui_preferences":
            right_title = "Preview"
            right = [("Interface scale", str(_field_value(
                         tab_id, "ui_scale", settings))),
                     ("Colour vision", str(_field_value(
                         tab_id, "colour_vision", settings))),
                     ("Good / bad", "green / red (or Okabe-Ito)"),
                     ("Accent", "your club colour"),
                     ("Density", "EHM-dense tables"),
                     ("Window positions", "remembered if on"),
                     ("Keyboard", "Esc back · arrows step replay"),
                     ("Tables", "click headers to sort"),
                     ("Player names", "click for player card"),
                     ("Right-click", "context actions")]
        elif tab_id == "simulation":
            detail = getattr(gm, "sim_detail", None) or {}
            right_title = "Career simulation state"
            right = [("Your club", getattr(team, "team_name", "—")),
                     ("Date", str(getattr(gm, "current_date", "—"))[:10]),
                     ("NHL detail", str(detail.get("NHL", "full"))),
                     ("AHL detail", str(detail.get("AHL", "quick"))),
                     ("Watch mode", get_watch_mode()),
                     ("Scoring rate", str(_field_value(
                         tab_id, "scoring_rate", settings))),
                     ("Auto-continue", "non-game days if on"),
                     ("Daily results", "window if on"),
                     ("Game viewer", "visualizer if on")]
        elif tab_id == "notifications":
            right_title = "Sound cues in the game"
            right = [("Goal horn", "your goals in Watch"),
                     ("Crowd swell", "big saves"),
                     ("Whistle", "stoppages"),
                     ("Confirm", "draft picks / signings"),
                     ("Cup fanfare", "championship"),
                     ("Volume", str(_field_value(
                         tab_id, "sound_volume", settings))),
                     ("Enabled", str(_field_value(
                         tab_id, "enable_sounds", settings))),
                     ("Test", "buttons below the panels"),
                     ("Off means", "fully silent"),
                     ("Applies", "immediately")]
        else:  # career
            snap, _ = club_snapshot_rows(self.game)
            right_title = "Your career"
            right = (snap + top_player_rows(self.game, 4))[:10]
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(8)
        grid = QGridLayout(); grid.setSpacing(8)
        grid.addWidget(self._dense_panel(
            "Current setup", current[:12], accent), 0, 0)
        grid.addWidget(self._dense_panel(
            right_title, right[:12], accent), 0, 1)
        grid.setColumnStretch(0, 1); grid.setColumnStretch(1, 1)
        lay.addLayout(grid, 1)
        if tab_id == "notifications":
            btns = QHBoxLayout(); btns.setSpacing(8)
            for label, cue in (("▶ Test goal horn", "goal"),
                               ("▶ Test confirm", "confirm"),
                               ("▶ Test whistle", "whistle")):
                b = QPushButton(label)
                b.clicked.connect(
                    lambda _=False, c=cue: self._test_sound(c))
                btns.addWidget(b)
            btns.addStretch()
            lay.addLayout(btns)
        return wrap

    def _test_sound(self, cue):
        try:
            from native_ui.sound_hooks import play
            ok = play(cue)
        except Exception:
            ok = False
        self._save_state.setText(
            f"Played {cue} cue ✓" if ok else
            "Sound is off or unavailable — enable Sound effects above.")
        self._clear_timer.start(3000)

    # -- world detail (lane D prompt 4) -------------------------------
    def _career_gm(self):
        gm = getattr(self.game, "game_manager", None) or self.game
        if gm is None or getattr(gm, "user_team", None) is None:
            return None
        return gm

    def _refresh_world_detail(self):
        if not hasattr(self, "_detail_rows"):
            return
        clear_layout(self._detail_rows)
        self._detail_combos = {}
        try:
            from sim_detail_levels import (LEVELS, estimate_note,
                                           normalize_level, picker_label)
        except Exception:
            self._detail_note.setText(
                "World detail controls unavailable.")
            return
        gm = self._career_gm()
        if gm is None:
            self._detail_note.setText(
                "No career loaded — detail level is chosen at new-game "
                "setup and can be changed here once a career is running. "
                + estimate_note())
            return
        self._detail_note.setText(
            "Applies from the next sim day and is saved with your "
            "career. The world's other leagues "
            "default to View Only — standings and prospect "
            "stats/development update weekly; upgrade any league to "
            "Enhanced for the full daily sim. " + estimate_note())
        detail = getattr(gm, "sim_detail", None) or {}
        # ECHL and KHL clubs exist only when the career was set up with
        # them; otherwise those leagues run with the rest of the world.
        clubs_in = {getattr(t, "league_name", "") for t in
                    getattr(getattr(gm, "league", None), "teams", None) or []}
        managed = ["NHL", "AHL"] + [k for k in ("ECHL", "KHL")
                                    if k in clubs_in]
        leagues = managed
        for lg in leagues:
            row = QHBoxLayout()
            lab = QLabel(lg)
            style_text(lab, "muted_blue", 13)
            lab.setMinimumWidth(60)
            row.addWidget(lab)
            combo = QComboBox()
            for val, _l, _d, _s in LEVELS:
                combo.addItem(picker_label(val), val)
            cur = normalize_level(
                detail.get(lg, "full" if lg == getattr(
                    gm, "user_league", "NHL") else "quick"))
            combo.setCurrentIndex(max(0, combo.findData(cur)))
            combo.currentIndexChanged.connect(
                lambda _i, league=lg, c=combo:
                    self._on_detail_changed(league, c.currentData()))
            row.addWidget(combo, 1)
            wrap = QWidget()
            wrap.setLayout(row)
            self._detail_rows.addWidget(wrap)
            self._detail_combos[lg] = combo
        # Lane E v102: per-prospect-league EHM detail levels.
        try:
            import pipeline_leagues as plg
            from sim_detail_levels import (PROSPECT_LEVELS,
                                           normalize_prospect_level,
                                           prospect_picker_label)
            from world_leagues import GROUPS, country_of
            rows = [(heading, lg) for heading, codes in GROUPS
                    for lg in codes if lg not in managed]
            shown = None
            for heading, lg in rows:
                if heading != shown:
                    shown = heading
                    head = QLabel(sentence(heading))
                    style_text(head, "muted", 12)
                    self._detail_rows.addWidget(head)
                row = QHBoxLayout()
                lab = QLabel(lg)
                lab.setToolTip(f"{plg.LEAGUES[lg]['name']}, "
                               f"{country_of(lg)}")
                style_text(lab, "muted_blue", 13)
                lab.setMinimumWidth(96)
                row.addWidget(lab)
                combo = QComboBox()
                for val, _l, _d, _s in PROSPECT_LEVELS:
                    combo.addItem(prospect_picker_label(val), val)
                cur = normalize_prospect_level(detail.get(lg))
                combo.setCurrentIndex(max(0, combo.findData(cur)))
                combo.currentIndexChanged.connect(
                    lambda _i, league=lg, c=combo:
                        self._on_detail_changed(league,
                                                c.currentData()))
                row.addWidget(combo, 1)
                wrap = QWidget()
                wrap.setLayout(row)
                self._detail_rows.addWidget(wrap)
                self._detail_combos[lg] = combo
        except Exception:
            pass

    def _on_detail_changed(self, league, value):
        gm = self._career_gm()
        if gm is None or not value:
            return
        if self._mp_host_only("World detail"):
            return
        try:
            from sim_detail_levels import (PROSPECT_LEAGUES,
                                           normalize_level,
                                           normalize_prospect_level)
            value = (normalize_prospect_level(value)
                     if league in PROSPECT_LEAGUES
                     else normalize_level(value))
        except Exception:
            pass
        detail = dict(getattr(gm, "sim_detail", None) or {})
        detail[league] = value
        gm.sim_detail = detail
        self._save_state.setText(
            f"Saved ✓ {league} detail: {value} (next sim day)")
        self._clear_timer.start(3000)

    # -- fields -------------------------------------------------------
    def _make_field_row(self, tab_id, label, key, widget, options, hint,
                        value):
        frame = QFrame()
        frame.setObjectName("tile")
        row = QHBoxLayout(frame)

        lab_col = QVBoxLayout()
        name = QLabel(label)
        name.setWordWrap(True)
        style_text(name, None, None, 700)
        lab_col.addWidget(name)
        if hint:
            h = QLabel(hint)
            h.setWordWrap(True)
            style_text(h, "muted", 12)
            lab_col.addWidget(h)
        row.addLayout(lab_col, 1)

        ctl_holder = QHBoxLayout()
        if widget in ("bool", "emailbool"):
            tgl = QPushButton()
            tgl.setCheckable(True)
            tgl.setObjectName("set-toggle")
            tgl.setCursor(Qt.PointingHandCursor)
            self._paint_toggle(tgl, bool(value))
            tgl.toggled.connect(
                lambda checked, k=key, t=tab_id, b=tgl:
                    self._on_setting_changed(t, k, bool(checked), b))
            ctl_holder.addWidget(tgl)
        elif widget == "multiselect":
            lst = QListWidget()
            lst.setSelectionMode(QAbstractItemView.MultiSelection)
            lst.setMaximumHeight(110)
            cur = set(value or [])
            for opt in options or []:
                lst.addItem(opt)
                if opt in cur:
                    lst.item(lst.count() - 1).setSelected(True)
            lst.itemSelectionChanged.connect(
                lambda t=tab_id, k=key, l=lst:
                    self._on_setting_changed(
                        t, k, [it.text() for it in l.selectedItems()], l))
            ctl_holder.addWidget(lst)
        elif widget == "slider":
            from ..widgets.scoring_slider import ScoringSlider
            ctl = ScoringSlider(value if value is not None else 1.0)
            ctl.rate_changed.connect(
                lambda rate, t=tab_id, k=key, c=ctl:
                    self._on_setting_changed(t, k, rate, c))
            ctl_holder.addWidget(ctl)
        elif widget == "text":
            edit = QLineEdit(str(value or ""))
            edit.editingFinished.connect(
                lambda t=tab_id, k=key, e=edit:
                    self._on_setting_changed(t, k, e.text(), e))
            ctl_holder.addWidget(edit)
        else:  # select
            combo = QComboBox()
            for opt in options or []:
                combo.addItem(opt)
            idx = combo.findText(str(value))
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.currentTextChanged.connect(
                lambda text, t=tab_id, k=key, c=combo:
                    self._on_setting_changed(t, k, text, c))
            ctl_holder.addWidget(combo)
        row.addLayout(ctl_holder)
        return frame

    @staticmethod
    def _paint_toggle(btn, on):
        btn.setChecked(on)
        btn.setText("On" if on else "Off")
        btn.setStyleSheet(
            "QPushButton#set-toggle { min-width: 84px; padding: 8px 0; "
            "border-radius: 6px; font-weight: 800; "
            f"background-color: {TOKENS['surface']}; color: {TOKENS['muted']}; border: none; }}"
            f"QPushButton#set-toggle:checked {{ background-color: {TOKENS['accent']}; "
            f"color: {TOKENS['text_strong']}; }}"
            f"QPushButton#set-toggle:hover {{ color: {TOKENS['text_strong']}; }}")

    def _set_watch(self, mode):
        ok, message = set_watch_mode(mode, self.game)
        self._save_state.setText("Saved ✓" if ok else message)
        self._clear_timer.start(2000)

    def _on_reset_clicked(self):
        """Mainline parity: confirmation dialog before the destructive
        reset, then every managed setting back to factory defaults and
        the UI rebuilt from the loader so it shows the reset values."""
        reply = modal.question(
            self, "Reset Settings",
            "Are you sure you want to reset all settings to defaults?\n\n"
            "This cannot be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return  # Cancelled / dismissed: nothing changes.
        ok, failures = reset_to_defaults()
        if not ok:
            details = "; ".join(
                f"{tab}.{key}: {err}" for tab, key, err in failures[:5])
            self._save_state.setText(f"Reset failed: {details}")
            return
        scale = getattr(self.main_window, "apply_ui_scale", None)
        if callable(scale):
            scale(get_ui_scale())
        self.refresh()
        self._save_state.setText("Reset to defaults ✓")
        self._clear_timer.start(2000)

    def _on_setting_changed(self, tab_id, key, value, control):
        """Immediate write with Saving.../Saved feedback (web parity)."""
        self._save_state.setText("Saving…")
        ok, msg = set_setting(tab_id, key, value)
        if ok:
            if key in ("ui_scale", "colour_vision"):
                apply = getattr(self.main_window, "apply_ui_scale", None)
                if callable(apply):
                    apply(get_ui_scale())
            self._paint_back(tab_id, key, control)
            self._save_state.setText("Saved ✓")
            self._clear_timer.start(2000)
        else:
            self._save_state.setText(f"Save failed: {msg}")
            # restore the previous value so the control shows the truth
            back = _field_value(tab_id, key, _read_settings())
            self._restore_control(tab_id, key, control, back)

    def _paint_back(self, tab_id, key, control):
        """Repaint the control from the verified loader value."""
        back = _field_value(tab_id, key, _read_settings())
        self._restore_control(tab_id, key, control, back)

    def _restore_control(self, tab_id, key, control, value):
        fields = {f[1]: f for f in _FIELDS.get(tab_id, [])}
        widget = fields.get(key, (None, None, "select", None, None))[2]
        if isinstance(control, QPushButton) and widget in ("bool",
                                                          "emailbool"):
            control.blockSignals(True)
            self._paint_toggle(control, bool(value))
            control.blockSignals(False)
        elif isinstance(control, QComboBox):
            control.blockSignals(True)
            idx = control.findText(str(value))
            if idx >= 0:
                control.setCurrentIndex(idx)
            control.blockSignals(False)
        elif isinstance(control, QListWidget):
            control.blockSignals(True)
            cur = set(value or [])
            for i in range(control.count()):
                control.item(i).setSelected(control.item(i).text() in cur)
            control.blockSignals(False)
        elif hasattr(control, "set_rate") and widget == "slider":
            control.set_rate(value if value is not None else 1.0)
        elif isinstance(control, QLineEdit):
            control.blockSignals(True)
            control.setText(str(value or ""))
            control.blockSignals(False)
