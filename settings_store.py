"""Settings store: defaults + load/merge for settings.json (no GUI).

Extracted verbatim from settings_window.py (structural pass5 lane D,
caller migration first): the native settings screen imported the Tk
settings_window module (which pulls modern_ui) only for
default_settings/load_settings. settings_window re-exports these
names so the legacy Tk entry and game_manager's lazy load_settings
are unchanged (identity-asserted in
tests/test_struct5_laneD_architecture.py). settings.json path
resolution is identical: this module lives beside settings_window.
"""
import json
import logging
import os

import user_paths

_log = logging.getLogger(__name__)


def default_settings():
    """Built-in settings defaults.

    Kept at module level so headless callers (e.g. main.get_settings)
    can read settings without constructing the SettingsWindow GUI.
    """
    return {
        'game_results': {
            'show_user_team_only': True,
            'default_leagues': ['National Hockey League'],
            'max_games_display': '50',
            'max_news_display': '10',
            'default_news_categories': ['Team News', 'League News',
                                        'Trades', 'Injuries']
        },
        'ui_preferences': {
            'theme': 'Dark (Current)',
            'font_size': 'Default',
            'auto_close_settings': False,
            'remember_window_positions': True,
            # Display-only composite ratings on the player card.
            # Default hidden (Caleb, 2026-12-31); toggling changes
            # nothing in sim/AI/scouting -- see player_profile.
            'show_composite_ratings': False
        },
        'simulation': {
            'simulation_speed': 'Fast (Current)',
            'auto_continue_non_game_days': False,
            'always_show_daily_results': True,
            'user_game_mode': 'ask',        # quick, ask or watch
            'use_game_viewer': False,
            'game_viewer_mode': 'Full Game',
            'draft_class_quality': 'Normal',
            'scoring_rate': 1.0,
            'scoring_level': 'Low (Current)'
        },
        'notifications': {
            'email_notifications': {
                'Trade Offers': True,
                'Contract Expiring Soon': True,
                'Injury Reports': True,
                'Player Milestones': False,
                'League News': False,
                'Draft Updates': True
            },
            'enable_sounds': True,
            'sound_volume': 'Medium'
        },
        'career': {
            # Muck's flag: user can choose whether the GM can be sacked.
            # True = board can sack you at 0 confidence (default, classic FM).
            # False = job is safe; confidence still affects budgets/morale.
            'gm_can_be_sacked': True,
        },
    }


def _merge_settings(defaults, loaded):
    """Recursively merge loaded settings into defaults (in place)."""
    for key, value in loaded.items():
        if key in defaults:
            if isinstance(value, dict) and isinstance(defaults[key], dict):
                _merge_settings(defaults[key], value)
            else:
                defaults[key] = value


def load_settings(path=None):
    """Load settings.json merged over defaults — no GUI involved.

    Used by main.get_settings() so reading settings never constructs
    (and flashes) a SettingsWindow.
    """
    # Lane K: settings live in user_data_dir() (outside the install
    # folder when frozen), never beside this module -- in the
    # one-folder build that was _internal/settings.json, which an
    # update moved into .rollback and the next update deleted.
    settings_file = path or user_paths.settings_path()
    settings = default_settings()
    try:
        if os.path.exists(settings_file):
            with open(settings_file, 'r', encoding='utf-8') as f:
                _merge_settings(settings, json.load(f))
    except Exception as e:
        _log.warning("could not load settings, using defaults: %s", e)
    return settings


def write_settings(settings, path=None):
    """Save the settings file in one step: a crash half-way leaves the old
    one whole. Raises OSError when it can't be written."""
    path = path or user_paths.settings_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    part = f"{path}.{os.getpid()}.part"
    try:
        with open(part, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        os.replace(part, path)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise
