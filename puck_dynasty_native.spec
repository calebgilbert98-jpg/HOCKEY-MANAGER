# PyInstaller spec for Puck Dynasty NATIVE (PySide6/Qt).
# Built by GitHub Actions on push to native-ui branch.
# No Flask, no browser, no web_ui -- pure Qt native application.

import os as _os

# Collect every native_ui screen/widget submodule.  Screens are loaded via
# dynamic __import__ in MainWindow._register_all_screens, which PyInstaller's
# static analysis cannot see -- without this, the Windows bundle ships with
# NO screens (setup wizard never appears, all nav clicks silently fail).
#
# NOTE: We scan the filesystem directly instead of using
# PyInstaller.utils.hooks.collect_submodules, because collect_submodules
# needs the package importable at spec-parse time and can return empty
# silently on the GitHub runner.  This scan cannot fail silently.

block_cipher = None

_spec_dir = _os.path.dirname(_os.path.abspath(SPEC))

# --- PD-29 BUILD stamp begin -------------------------------------------
# The commit this bundle is made from (packaging/build_stamp.py).
import runpy as _runpy
_build_file = _runpy.run_path(
    _os.path.join(_spec_dir, "packaging", "build_stamp.py"))[
        "build_file"](_spec_dir)
# --- PD-29 BUILD stamp end ---------------------------------------------
# R18/S1-2: every engine module the game can import, static or by a literal
# importlib/__import__ name, kept in alphabetical order. The modules import
# cleanly without tkinter, which is left out of the bundle. The old Tk "main"
# module is the one dynamic target left out on purpose.
# tests/test_r18_bundle_hygiene.py compares this list with the code; it says
# what to add when one is missing.
_ENGINE_ALLOWLIST = [
    "accolades",
    "adaptive_personalities",
    "adaptive_rivals",
    "advanced_metrics",
    "ahl_league",
    "ahl_narratives",
    "ahl_system",
    "ai_extension_planning",
    "ai_gm_identity",
    "ai_squad_planner",
    "ai_team_management",
    "all_star",
    "analytics",
    "analytics_scouting",
    "arena_atmosphere",
    "assistant_coaches",
    "assistant_gm_delegate",
    "assistant_gm_explain",
    "async_mp_league",
    "async_trade_assets",
    "attribute_composites",
    "auto_lineup",
    "auto_resolve",
    "automated_season_flow",
    "awards_ceremony",
    "awards_race",
    "branding",
    "bulk_event_model",
    "buyout_math",
    "buyout_window",
    "career_past",
    "cap_ecosystem",
    "captaincy_change",
    "captaincy_growth",
    "category_overall",
    "club_finances",
    "clutch",
    "coach_checkins",
    "coach_meeting_window",
    "coach_practice",
    "coach_records",
    "coach_role_requests",
    "coach_season_meeting",
    "commentary_micro_events",
    "commissioner_era",
    "composite_events",
    "fight_night",
    "condition_system",
    "condition_ui",
    "controversy_system",
    "coordinate_simulation",
    "crash_report",
    "csv_roster_importer",
    "ctk_theme",
    "daily_news",
    "database_generator",
    "database_manager",
    "day_sim_loading",
    "decision_journal",
    "definitions_ledger",
    "deployment_policy",
    "development_authority",
    "draft_day_trades",
    "draft_engine",
    "draft_generator",
    "draft_lottery",
    "draft_night",
    "draft_recap",
    "draft_stories",
    "drama_events",
    "dressing_room",
    "ehm_world",
    "engine_contract",
    "enhanced_practice_system",
    "euro_free_agents",
    "event_days",
    "expansion_live",
    "extension_talks",
    "exploit_rulings_pd21",
    "fan_narratives",
    "fan_sentiment",
    "fantasy_draft",
    "fantasy_draft_view",
    "fog_integrity",
    "form_rating",
    "franchise_records_seed",
    "game_classes",
    "game_manager",
    "game_manager_captaincy",
    "game_manager_inbox",
    "game_manager_mp",
    "generation_diversity",
    "gm_difficulty",
    "goalie_personality",
    "goalie_pull",
    "grade_ladder",
    "headlines",
    "history_engine",
    "hitting_model",
    "host_rulings",
    "iconic_games",
    "immortality",
    "impact_system",
    "injury_data",
    "international",
    "invariant_checker",
    "ir_system",
    "league_digest",
    "league_history",
    "league_memory",
    "league_rule_sheets",
    "league_structure_validator",
    "line_chemistry",
    "power_play",
    "bad_blood",
    "where_to_live",
    "second_career",
    "hockey_families",
    "pair_chemistry",
    "star_pacts",
    "rumour_mill",
    "locker_room",
    "manager_career",
    "manager_hub_window",
    "market_value",
    "matchups",
    "media_engine",
    "media_rumors",
    "media_system",
    "mesh_system",
    "milestones",
    "modern_ui",
    "modern_widgets",
    "momentum",
    "mp_routes",
    "multiplayer",
    "multiplayer.acting_host",
    "multiplayer.async_bridge",
    "multiplayer.fantasy_room",
    "world_leagues",
    "multiplayer.fog_redact",
    "multiplayer.host_contracts",
    "multiplayer.host_drafts",
    "multiplayer.host_roster",
    "multiplayer.host_staff",
    "multiplayer.host_trades",
    "multiplayer.net_client",
    "multiplayer.net_host",
    "multiplayer.protocol",
    "multiplayer.snapshot",
    "multiplayer.spectator",
    "name_safety",
    "narrative_incidents",
    "narrative_ledger",
    "native_ui",
    "native_ui.app_icon",
    "native_ui.brand",
    "native_ui.crash_dialog",
    "native_ui.degraded",
    "native_ui.depth_registration",
    "native_ui.dialogs",
    "native_ui.dialogs.boxscore",
    "native_ui.dialogs.daily_results",
    "native_ui.dialogs.modal",
    "native_ui.dialogs.recall_picker",
    "native_ui.dialogs.shortcuts",
    "native_ui.dialogs.vezina_ballot",
    "native_ui.dialogs.sim_progress",
    "native_ui.hub_theme",
    "native_ui.icons",
    "native_ui.room_mood",
    "native_ui.skin",
    "native_ui.wording",
    "native_ui.hub_widgets_data",
    "native_ui.launcher_app",
    "native_ui.launcher_content",
    "native_ui.launcher_core",
    "native_ui.main_window",
    "native_ui.onboarding_overlay",
    "native_ui.palette",
    "native_ui.profile_common",
    "native_ui.profile_tabs_person",
    "native_ui.profile_tabs_play",
    "native_ui.safe",
    "native_ui.screens",
    "native_ui.screens.ahl",
    "native_ui.screens.almanac",
    "native_ui.screens.room_tab",
    "native_ui.screens.world_leagues",
    "native_ui.screens.looks",
    "native_ui.screens.analytics",
    "native_ui.screens.async_mp",
    "native_ui.screens.availability_rows",
    "native_ui.screens.awards_ceremony",
    "native_ui.screens.base",
    "native_ui.screens.calendar",
    "native_ui.screens.camp",
    "native_ui.screens.captains",
    "native_ui.screens.club_finances_tab",
    "native_ui.screens.coach_checkin",
    "native_ui.screens.compare",
    "native_ui.screens.contract_negotiation",
    "native_ui.screens.contracts",
    "native_ui.screens.deadline",
    "native_ui.screens.decision_journal",
    "native_ui.screens.depth_common",
    "native_ui.screens.development",
    "native_ui.screens.draft",
    "native_ui.screens.draft_central",
    "native_ui.screens.draft_recap",
    "native_ui.screens.award_races",
    "native_ui.screens.news_pages",
    "native_ui.screens.wrapped_so_far",
    "native_ui.screens.coach_hiring_tab",
    "native_ui.screens.groups_tab",
    "native_ui.screens.rivalries_tab",
    "native_ui.screens.talk_tab",
    "native_ui.screens.fa_frenzy",
    "native_ui.screens.fantasy_draft",
    "native_ui.screens.finances",
    "native_ui.screens.fog_display",
    "native_ui.screens.free_agents",
    "native_ui.screens.gm_options",
    "native_ui.screens.gm_relationships",
    "native_ui.screens.history",
    "native_ui.screens.history_book",
    "native_ui.screens.inbox",
    "native_ui.screens.jersey_numbers",
    "native_ui.screens.launcher",
    "native_ui.screens.lines",
    "native_ui.screens.lineup_source",
    "native_ui.screens.lottery",
    "native_ui.screens.main_menu",
    "native_ui.screens.manager",
    "native_ui.screens.media_center",
    "native_ui.screens.morale",
    "native_ui.screens.multiplayer",
    "native_ui.screens.news",
    "native_ui.screens.offer_sheets",
    "native_ui.screens.offseason_programs",
    "native_ui.screens.onboarding",
    "native_ui.screens.player_editor",
    "native_ui.screens.player_profile",
    "native_ui.screens.playoffs",
    "native_ui.screens.practice_center",
    "native_ui.screens.recall_picker",
    "native_ui.screens.records",
    "native_ui.screens.replay",
    "native_ui.screens.roster",
    "native_ui.screens.save",
    "native_ui.screens.schedule",
    "native_ui.screens.scout_synthesis_tab",
    "native_ui.screens.scout_cards",
    "native_ui.screens.scouting",
    "native_ui.screens.season_flow",
    "native_ui.screens.season_goals",
    "native_ui.screens.season_meeting",
    "native_ui.screens.season_meeting_helpers",
    "native_ui.screens.season_summary",
    "native_ui.screens.season_wrapped",
    "native_ui.screens.settings",
    "native_ui.screens.setup",
    "native_ui.screens.shortlist",
    "native_ui.screens.shot_chart_viewer",
    "native_ui.screens.spice",
    "native_ui.screens.staff",
    "native_ui.screens.staff_detail",
    "native_ui.screens.staff_market_tab",
    "native_ui.screens.standings",
    "native_ui.screens.stats",
    "native_ui.screens.systems_circumstance",
    "native_ui.screens.systems_common",
    "native_ui.screens.systems_condition",
    "native_ui.screens.systems_deployment",
    "native_ui.screens.systems_discipline",
    "native_ui.screens.systems_rivalry",
    "native_ui.screens.tactical_report_tab",
    "native_ui.screens.tactics",
    "native_ui.screens.playoff_tree",
    "native_ui.screens.tactics_boards",
    "native_ui.screens.team",
    "native_ui.screens.team_analytics",
    "native_ui.screens.trade_block",
    "native_ui.screens.trades",
    "native_ui.screens.universe_packs",
    "native_ui.screens.waivers",
    "native_ui.screens.watch",
    "native_ui.sim_to_date",
    "native_ui.sound_hooks",
    "native_ui.team_colors",
    "native_ui.theme",
    "native_ui.update_dialog",
    "native_ui.updater",
    "native_ui.user_errors",
    "native_ui.utils",
    "native_ui.watch_ledger",
    "native_ui.widgets",
    "native_ui.widgets.attribute_bar",
    "native_ui.widgets.conversation",
    "native_ui.widgets.league_dots",
    "native_ui.widgets.league_rank",
    "native_ui.widgets.race_lines",
    "native_ui.widgets.rolling_goals",
    "native_ui.widgets.career_sheet",
    "native_ui.widgets.season_strip",
    "native_ui.widgets.system_board",
    "native_ui.widgets.context_menu",
    "native_ui.widgets.name_actions",
    "native_ui.widgets.matchup",
    "native_ui.widgets.player_table",
    "native_ui.widgets.rink",
    "native_ui.widgets.shell",
    "native_ui.widgets.ticker",
    "native_ui.widgets.scoring_slider",
    "native_ui.widgets.visualizer_qt",
    "new_game_config",
    "nhl_records",
    "nhl_schedule_rules",
    "nhl_teams",
    "offseason_programs",
    "ot_drama",
    "outdoor_games",
    "parity_engine",
    "pbp_sound",
    "pbp_visual_sim",
    "people_systems",
    "performance_optimizations",
    "physicality",
    "pipeline_leagues",
    "league_market",
    "league_playoffs",
    "managed_leagues",
    "pipeline_live",
    "pipeline_world",
    "player_archetypes",
    "player_browser",
    "player_context_menu",
    "player_decision",
    "player_development_system",
    "player_generator",
    "player_traits",
    "player_views",
    "playoff_system",
    "popup_system",
    "position_specific_attributes",
    "position_training",
    "position_utils",
    "positional_rules",
    "possession_model",
    "potential_bands",
    "progress_window",
    "prospect_accolades",
    "prospect_development",
    "prospect_world",
    "quick_sim",
    "real_cap_data",
    "real_ntc_data",
    "reputation_system",
    "revolutionary_systems",
    "rfa_system",
    "rng_state",
    "roster_limits",
    "salary_cap_system",
    "save_load_system",
    "save_load_view",
    "save_realism",
    "save_references",
    "save_repair",
    "scenario_composites",
    "scoring_balance",
    "scout_perception",
    "scout_synthesis",
    "scout_tiering",
    "scouting",
    "scouting_profiles",
    "scouting_window_helpers",
    "season_goals",
    "season_intensity",
    "season_review",
    "selftest",
    "settings_store",
    "shift_engine",
    "shortlist_system",
    "shot_charts",
    "sim_detail_levels",
    "sim_progress",
    "simulation",
    "six_on_five",
    "spatial_hockey_engine",
    "staff_market",
    "staff_morale",
    "staff_poaching",
    "staff_renewals",
    "star_development",
    "stars",
    "story_arcs",
    "tactical_report",
    "tactics",
    "team_clutch",
    "team_draft_boards",
    "team_fatigue",
    "team_identity_system",
    "telemetry",
    "tk_compat",
    "trade_brain",
    "trade_deadline_manager",
    "trade_engine",
    "trade_market",
    "trade_negotiation",
    "trade_reaction",
    "trade_storylines",
    "training_camp",
    "transaction_windows",
    "ufa_consideration",
    "ui_scale",
    "ui_theme_system",
    "universe_packs",
    "user_paths",
    "visualizer_engine",
    "waiver_logic",
    "waiver_system",
    "workflow_inbox",
    "world_event_scheduler",
]
_first_party = _ENGINE_ALLOWLIST

def _collect_screens():
    """Scan native_ui/screens/*.py and native_ui/widgets/*.py directly."""
    mods = []
    for pkg, subdir in [('native_ui.screens', 'native_ui/screens'),
                        ('native_ui.widgets', 'native_ui/widgets')]:
        d = _os.path.join(_spec_dir, subdir)
        if _os.path.isdir(d):
            for f in _os.listdir(d):
                if f.endswith('.py') and f != '__init__.py':
                    mods.append(f"{pkg}.{f[:-3]}")
    return sorted(mods)

_screen_mods = _collect_screens()

# Fail fast at spec-parse time if the scan found nothing -- a broken
# bundle (0 screens) is worse than a failed build.  This turns the
# silent v0.26.25-v0.26.28 failure into a loud build error.
if not _screen_mods:
    raise RuntimeError(
        "FATAL: _collect_screens() found 0 modules in native_ui/screens/ "
        f"and native_ui/widgets/ under {_spec_dir}. Refusing to build a "
        "bundle with no screens."
    )
print(f"### puck_dynasty_native.spec: {_screen_mods.__len__()} screen/widget modules will be bundled as hiddenimports")

a = Analysis(
    ['puck_dynasty_native.py'],
    # Explicit pathex: PyInstaller must resolve hiddenimports like
    # 'native_ui.screens.setup' against the repo root.  Relying on the
    # implicit script-dir entry proved fragile (2 modules silently
    # dropped in v0.26.29).
    pathex=[_spec_dir],
    binaries=[],
    # Only what the game reads: portraits, logo and icon, VERSION and BUILD
    # for crash reports, and the documents a player gets.
    datas=[
        ('assets/web_portraits', 'assets/web_portraits'),
        ('assets/puck_dynasty_theme.json', 'assets'),
        ('assets/brand', 'assets/brand'),
        ('puck_dynasty_icon.ico', '.'),
        ('PUCK DYNASTY LOGO.png', '.'),
        ('VERSION', '.'),
        (_build_file, '.'),
        ('QUICKSTART.md', '.'),
        ('CRASH_REPORTING.md', '.'),
        # Tester packet docs: a packaged build must carry the same
        # docs the source zip ships (lane D: these were absent).
        ('TESTER_PACKET.md', '.'),
        ('KNOWN_ISSUES.md', '.'),
        ('SAVE_COMPATIBILITY.md', '.'),
        ('CHANGELOG.md', '.'),
        # The launcher's patch notes, in players' words.
        ('packaging/whats_new.txt', 'packaging'),
        ('BETA_CHECKLIST.md', '.'),
        # Item 3: shipped fictional universe pack + format doc.
        ('universe_pack_samples', 'universe_pack_samples'),
        ('UNIVERSE_PACKS.md', '.'),
        # Item 4: club finances doc.
        ('CLUB_FINANCES.md', '.'),
    ],
    hiddenimports=[
        'PIL', 'PIL.Image', 'PIL.ImageDraw',
        'PIL.ImageFont', 'PIL.ImageOps',
        'PySide6', 'PySide6.QtWidgets', 'PySide6.QtCore', 'PySide6.QtGui',
        'native_ui', 'native_ui.main_window', 'native_ui.theme',
        'native_ui.app_icon', 'native_ui.updater',
        'native_ui.update_dialog',
        'native_ui.screens', 'native_ui.screens.base',
        # Explicit: these two were silently dropped by PyInstaller in v0.26.38
        # despite being in _screen_mods. Force them.
        'native_ui.screens.draft', 'native_ui.screens.morale',
        'native_ui.widgets', 'native_ui.widgets.player_table',
        'native_ui.widgets.attribute_bar',
        # Explicit: dialog modules. Some are imported inside functions
        # (deferred), which PyInstaller's static analysis can miss.
        # R17: native_ui/utils.py is only imported inside functions too
        # (to_web_team / TEAM_ABBR / _clean_position), so force it here.
        'native_ui.utils', 'native_ui.palette',
        'native_ui.sound_hooks',
        'native_ui.dialogs', 'native_ui.dialogs.modal',
        'native_ui.dialogs.sim_progress', 'native_ui.dialogs.daily_results',
        'native_ui.dialogs.boxscore', 'native_ui.dialogs.recall_picker',
        'native_ui.dialogs.shortcuts', 'native_ui.dialogs.vezina_ballot',
    ] + _screen_mods \
      + _first_party,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'flask', 'werkzeug', 'jinja2',
        'tkinter', 'customtkinter',
        # Quarantined from the package; source moved to
        # archive/legacy_tk_2026-12-29/ in Item 10 (2026-12-29) --
        # excludes kept so a stray import cannot re-bundle them.
        # (fresh-audit lane D + fix2
        # lane B, 2026-12-27): legacy Tk entry + dead engines/views
        # with NO live closure importer. Source stays in tree;
        # PyInstaller must never pull them in via a stray static
        # import. ui_components left the closure in fix2 lane B
        # (shortlist_system's unreachable PlayerProfileWindow fallback
        # removed); player_faces' only importer is quarantined main.
        # NOT quarantined (still shipped): ctk_theme,
        # modern_ui, modern_widgets,
        # coordinate_simulation, pbp_visual_sim -- each still has
        # importers inside the closure, so excluding them now would
        # silently kill features; caller migration must come first.
        # Exact importer census is a CI ratchet:
        # tests/test_struct6_laneD_architecture.py RED_LIST_IMPORTERS
        # (struct6 lane D, 2026-12-28; blockers in
        # qa_struct6_laneD/REPORT.md). No native_ui module imports
        # any red-list module; remaining importers are engine/Tk-dual
        # modules owned outside the UI lane.
        # Pass4 lane D quarantined after caller migration:
        # analytics_hub (manager screen -> native analytics ports),
        # new_game_setup + roster_import_wizard + ehm_roster_importer
        # (native setup -> new_game_config; Tk wizard/EHM-db import
        # were unreachable in the native bundle). Closure 323 -> 320.
        'main',
        'player_agency', 'development_uncertainty',
        'advanced_stats_analytics', 'rink_geometry', 'bulk_ai_club',
        'ui_components', 'player_faces',
        'analytics_hub', 'new_game_setup', 'roster_import_wizard',
        'ehm_roster_importer',
        # Pass5 lane D quarantined after caller migration:
        # windows + staff_management_window + trade_deadline_center
        # (fantasy_draft/event_day_hubs host-provided Tk views,
        # trade_deadline_center mp_routes, dead deadline import
        # removed) and their exclusive deps player_filters /
        # player_view_ui / ui_widgets. Closure 320 -> 315.
        # settings_store extracted from settings_window (native
        # settings screen no longer imports the Tk module;
        # settings_window remains via game_manager only).
        'windows', 'staff_management_window', 'trade_deadline_center',
        'player_filters', 'player_view_ui', 'ui_widgets',
        # Pass6 lane D quarantined after caller migration:
        # GAME_VIEWER (game_manager.launch_game_viewer_with_sim takes
        # a host-provided viewer; legacy main passes its own import)
        # + settings_window (game_manager.get_settings ->
        # settings_store, the verbatim extract it re-exports) and
        # exclusive dep scroll_manager. Closure 315 -> 312.
        'GAME_VIEWER', 'settings_window', 'scroll_manager',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PuckDynasty',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='puck_dynasty_icon.ico',
    version='packaging/version_info.txt',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PuckDynasty',
)
