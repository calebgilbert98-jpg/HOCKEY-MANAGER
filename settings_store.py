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
import os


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
            'remember_window_positions': True
        },
        'simulation': {
            'simulation_speed': 'Fast (Current)',
            'auto_continue_non_game_days': False,
            'always_show_daily_results': True,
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
    settings_file = path or os.path.join(os.path.dirname(__file__),
                                         'settings.json')
    settings = default_settings()
    try:
        if os.path.exists(settings_file):
            with open(settings_file, 'r') as f:
                _merge_settings(settings, json.load(f))
    except Exception as e:
        print(f"Error loading settings: {e}")
    return settings
