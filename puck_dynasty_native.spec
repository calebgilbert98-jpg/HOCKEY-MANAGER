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
# Provenance: a release bundle must name the exact commit it was built
# from. CI sets $GITHUB_SHA automatically (no workflow edit needed);
# $PD_BUILD_COMMIT overrides for local release builds. The stamp is
# written into the repo BUILD file before Analysis collects it as
# datas, so the full zip, the installer payload and the launcher all
# carry it (update payloads re-stamp the same SHA in
# packaging/make_update_manifest.py). Fail loud, never silently ship
# the "dev" placeholder from CI: a malformed SHA, or a GitHub Actions
# run with no SHA at all, aborts the build. A plain local build with
# no env keeps the placeholder and is visibly a dev build.
import re as _re
_build_sha = (_os.environ.get("PD_BUILD_COMMIT")
              or _os.environ.get("GITHUB_SHA") or "").strip().lower()
if _build_sha:
    if not _re.fullmatch(r"[0-9a-f]{7,64}", _build_sha):
        raise RuntimeError(
            "PD-29: PD_BUILD_COMMIT/GITHUB_SHA is not a commit SHA: "
            f"{_build_sha!r} -- refusing to stamp a bogus BUILD")
    with open(_os.path.join(_spec_dir, "BUILD"), "w") as _f:
        _f.write(_build_sha + "\n")
    print(f"### PD-29 BUILD stamp: {_build_sha}")
elif _os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError(
        "PD-29: GitHub Actions build with no GITHUB_SHA -- refusing "
        "to ship a release bundle stamped 'dev'")
# --- PD-29 BUILD stamp end ---------------------------------------------
# R18/S1-2: explicit engine allowlist.  This list is the exact closure of
# the entry script (puck_dynasty_native) + native_ui over BOTH static
# imports and literal dynamic imports (importlib.import_module("x") /
# __import__("x")) -- dynamic targets such as popup_system (day-gate
# pending items), playoff_system, fantasy_draft,
# enhanced_practice_system, shortlist_system and windows were previously
# absent from the bundle, so those features silently died in the exe.
# Every module here imports cleanly with tkinter/customtkinter blocked
# (guarded Tk imports + stub widget bases; the spec hard-excludes both
# libraries).  The one excluded dynamic target is the legacy Tk "main"
# module (guarded optional fallback only).  Regenerate with the r18
# closure analyzer (tests/test_r18_bundle_hygiene.py asserts completeness
# and bundle-simulation imports of every dynamic target).
# 2026-12-30 v0.26.94 closure sync: exploit_rulings_pd21,
# form_rating entered the closure (PD-21 rulings, PD-14/15 form).
# 2026-12-29 closure sync: generation_diversity, host_rulings,
# position_utils, native_ui.app_icon, native_ui.update_dialog,
# native_ui.updater, native_ui.screens.availability_rows,
# native_ui.screens.lineup_source, native_ui.screens.spice
# entered the closure (updater/icon, host rulings, shared
# position/lineup/availability helpers, screen spice) without
# an allowlist update; r18 + struct3/4/5/6 laneD guards red.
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
    "auto_resolve",
    "automated_season_flow",
    "awards_ceremony",
    "awards_race",
    "branding",
    "buyout_math",
    "buyout_window",
    "cap_ecosystem",
    "captaincy_change",
    "captaincy_growth",
    "category_overall",
    "clutch",
    "club_finances",
    "scout_synthesis",
    "tactical_report",
    "workflow_inbox",
    # Item 10 (2026-12-29): closure modules Items 1-9 + earlier work
    # added without updating this allowlist (r18 was failing); plus
    # game_manager_mp, the Item 10 GameManager extract.
    "bulk_event_model",
    "coach_role_requests",
    "decision_journal",
    "development_authority",
    "draft_engine",
    "game_manager_mp",
    "game_manager_captaincy",  # 2026-12-31 captaincy extract
    "game_manager_inbox",  # PD-30 2026-12-31 inbox/presser extract
    "gm_difficulty",
    "native_ui.screens.club_finances_tab",
    "native_ui.screens.decision_journal",
    "native_ui.screens.universe_packs",
    "staff_market",
    "universe_packs",
    "coach_checkins",
    "coach_meeting_window",
    "coach_practice",
    "coach_records",
    "coach_season_meeting",
    "commentary_micro_events",
    "commissioner_era",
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
    "definitions_ledger",
    "deployment_policy",
    "draft_day_trades",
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
    "event_day_hubs",
    "expansion_live",
    "fan_narratives",
    "fan_sentiment",
    "exploit_rulings_pd21",
    "fantasy_draft",
    # PD-30 tranche 2 (2026-12-31): Tk FantasyDraftView split out of
    # fantasy_draft into fantasy_draft_view (verbatim); it stays in
    # the closure via fantasy_draft's lazy re-export, same shipped
    # code as before the split. Quarantine = drop re-export + this.
    "fantasy_draft_view",
    "fog_integrity",
    "form_rating",
    "franchise_records_seed",
    "game_classes",
    "game_manager",
    "generation_diversity",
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
    "multiplayer.async_bridge",
    "multiplayer.net_client",
    "multiplayer.net_host",
    "multiplayer.protocol",
    "multiplayer.snapshot",
    "name_safety",
    "narrative_incidents",
    "narrative_ledger",
    "native_ui",
    "native_ui.app_icon",
    # PD-30 bundle verify: crash_dialog / onboarding_overlay /
    # user_errors are deferred-imported by the entry script /
    # main_window but were missing from the allowlist -- r18 red
    # on the base tree; frozen builds would lose those paths.
    "native_ui.crash_dialog",
    "native_ui.onboarding_overlay",
    "native_ui.user_errors",
    "native_ui.degraded",
    "native_ui.depth_registration",
    "native_ui.dialogs",
    "native_ui.dialogs.boxscore",
    "native_ui.dialogs.daily_results",
    "native_ui.dialogs.expansion_protection",
    "native_ui.dialogs.modal",
    "native_ui.dialogs.recall_picker",
    "native_ui.dialogs.shortcuts",
    "native_ui.dialogs.sim_progress",
    "native_ui.hub_theme",
    "native_ui.hub_widgets_data",
    "native_ui.main_window",
    "native_ui.palette",
    "native_ui.safe",
    "native_ui.sim_to_date",
    "native_ui.screens",
    "native_ui.screens.ahl",
    "native_ui.screens.almanac",
    "native_ui.screens.analytics",
    "native_ui.screens.async_mp",
    "native_ui.screens.availability_rows",
    "native_ui.screens.awards_ceremony",
    "native_ui.screens.base",
    "native_ui.screens.calendar",
    "native_ui.screens.camp",
    "native_ui.screens.captains",
    "native_ui.screens.coach_checkin",
    "native_ui.screens.compare",
    "native_ui.screens.contract_negotiation",
    "native_ui.screens.contracts",
    "native_ui.screens.deadline",
    "native_ui.screens.depth_common",
    "native_ui.screens.development",
    "native_ui.screens.draft",
    "native_ui.screens.draft_central",
    "native_ui.screens.draft_recap",
    "native_ui.screens.dressing_room",
    "native_ui.screens.fa_frenzy",
    "native_ui.screens.fantasy_draft",
    "native_ui.screens.finances",
    "native_ui.screens.fog_display",
    "native_ui.screens.free_agents",
    "native_ui.screens.gm_options",
    "native_ui.screens.gm_relationships",
    "native_ui.screens.history",
    "native_ui.screens.inbox",
    "native_ui.screens.jersey_numbers",
    "native_ui.screens.lines",
    "native_ui.screens.lineup_source",
    "native_ui.screens.lottery",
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
    "native_ui.screens.main_menu",
    "native_ui.screens.launcher",
    "native_ui.launcher_content",
    "native_ui.launcher_core",
    "native_ui.launcher_app",
    "native_ui.screens.save",
    "native_ui.screens.schedule",
    "native_ui.screens.scouting",
    "native_ui.screens.scout_synthesis_tab",
    "native_ui.screens.tactical_report_tab",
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
    "native_ui.screens.standings",
    "native_ui.screens.stats",
    "native_ui.screens.systems_circumstance",
    "native_ui.screens.systems_clutch",
    "native_ui.screens.systems_common",
    "native_ui.screens.systems_condition",
    "native_ui.screens.systems_deployment",
    "native_ui.screens.systems_discipline",
    "native_ui.screens.systems_rivalry",
    "native_ui.screens.tactics",
    "native_ui.screens.team",
    "native_ui.screens.team_analytics",
    "native_ui.screens.trade_block",
    "native_ui.screens.trades",
    "native_ui.screens.waivers",
    "native_ui.screens.watch",
    "native_ui.sound_hooks",
    "native_ui.team_colors",
    "native_ui.theme",
    "native_ui.update_dialog",
    "native_ui.updater",
    "native_ui.watch_ledger",
    "native_ui.utils",
    "native_ui.widgets",
    "native_ui.widgets.attribute_bar",
    "native_ui.widgets.context_menu",
    "native_ui.widgets.name_actions",
    "native_ui.widgets.player_table",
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
    "prospect_world",  # v102 lane E prospect pyramid (2026-12-31)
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
    # Cleanup tranche 3 (2026-12-31): Tk SaveLoadView/SaveLoadWindow
    # split out of save_load_system into save_load_view (verbatim);
    # it stays in the closure via save_load_system's lazy re-export,
    # same shipped code as before the split. Quarantine = drop
    # re-export + this entry.
    "save_load_view",
    "save_realism",
    "save_references",
    "save_repair",
    "scenario_composites",
    "scoring_balance",
    "scout_perception",
    "scout_tiering",
    "scouting",
    "scouting_profiles",
    "scouting_window_helpers",
    "season_goals",
    "season_intensity",
    "season_review",
    "settings_store",
    "shift_engine",
    "shortlist_system",
    "shot_charts",
    "sim_detail_levels",
    "sim_progress",
    "simulation",
    "six_on_five",
    "spatial_hockey_engine",
    "staff_morale",
    "staff_poaching",
    "staff_renewals",
    "star_development",
    "stars",
    "story_arcs",
    "tactics",
    "team_clutch",
    "team_draft_boards",
    "team_fatigue",
    "team_identity_system",
    "telemetry",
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
    "selftest",
    "ui_theme_system",
    "user_paths",
    "visualizer_engine",
    "waiver_logic",
    "waiver_system",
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
    # Datas trimmed 2026-12-25 (perf/data/onboarding lane): icons/ and
    # the Tk-era banners/logo/background (~23MB) have no native-UI
    # reader; only portraits + theme are loaded at runtime. VERSION +
    # player docs added so packaged crash reports carry the real
    # version and testers actually receive the quickstart.
    datas=[
        ('PUCKDYNASTYRINKCOMPLETE.png', '.'),
        ('hockey_rink.png', '.'),
        ('assets/portraits', 'assets/portraits'),
        ('assets/web_portraits', 'assets/web_portraits'),
        ('assets/puck_dynasty_theme.json', 'assets'),
        ('puck_dynasty_icon.ico', '.'),
        ('PUCK DYNASTY LOGO.png', '.'),
        ('VERSION', '.'),
        ('BUILD', '.'),
        ('QUICKSTART.md', '.'),
        ('CRASH_REPORTING.md', '.'),
        # Tester packet docs: a packaged build must carry the same
        # docs the source zip ships (lane D: these were absent).
        ('TESTER_PACKET.md', '.'),
        ('KNOWN_ISSUES.md', '.'),
        ('SAVE_COMPATIBILITY.md', '.'),
        ('CHANGELOG.md', '.'),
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
        'native_ui.dialogs.shortcuts',
        'native_ui.dialogs.expansion_protection',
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
    upx=True,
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
    upx=True,
    upx_exclude=[],
    name='PuckDynasty',
)
