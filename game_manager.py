"""Puck Dynasty game manager - UI-agnostic game logic.

This module contains the GameManager class which holds all game state
and pure game logic. It has NO Tkinter, NO Qt, NO UI dependencies.
It can be imported and instantiated without any display.

The native Qt UI (native_ui/) uses GameManager directly. The legacy
Tkinter UI was quarantined 2026-12-29 (archive/legacy_tk_2026-12-29/).
Multiplayer handlers live in game_manager_mp.MultiplayerMixin
(Item 10 extract); GameManager inherits them unchanged.
"""
import logging
import random
import importlib  # R18: deferred Tk-module imports below use
                  # importlib.import_module (invisible to PyInstaller's
                  # static analysis, which follows every static import
                  # statement, even deferred ones). Same names bound,
                  # same ImportError behavior in the bundle.
from datetime import date, timedelta, datetime

from game_classes import (
    League, Player, PlayerPosition, Staff, StaffRole,
    ScoutingReport, to_100_scale, position_label,
)
from game_classes import debug_print
from game_manager_mp import MultiplayerMixin, _player_needs_waivers  # noqa: F401  (re-export)

_log = logging.getLogger("puck_dynasty.game_manager")
from player_development_system import PlayerDevelopmentEngine
try:
    from quick_sim import roll_game_injury
except Exception:
    roll_game_injury = lambda team: None

try:
    from database_manager import initialize_game_database
except ImportError:
    initialize_game_database = None

try:
    from media_system import MediaSystem
except ImportError:
    MediaSystem = None

try:
    import manager_career
except ImportError:
    manager_career = None

SALARY_CAP = 104_000_000  # 2026-27 NHL cap (modern day)

START_DATE = date(datetime.now().year, 9, 1)  # start of preseason


# --- Blocker app registry (for headless/UI-agnostic blocker flows) ---
_BLOCKERS_APP = None


def _matchup_rows_of(sim):
    """Line-pair matchup rows off a finished sim (Item 6)."""
    try:
        import tactical_report as _tr
        return _tr.matchups_from_table(
            getattr(sim, "_matchup_chances", None))
    except Exception:
        return []


def _set_blockers_app(app):
    global _BLOCKERS_APP
    _BLOCKERS_APP = app


def _blockers_app():
    app = _BLOCKERS_APP
    if app is not None:
        return app
    try:
        _tk = importlib.import_module("tkinter")
        _root = _tk._default_root
        if _root is not None and hasattr(_root, "get_continue_state"):
            return _root
    except Exception:
        _log.debug("blockers-app Tk probe failed", exc_info=True)
    return None


def release_allocator_memory():
    """Return freed arenas to the OS after bulk transients (save/load
    serialization, monthly prune). Retained state is untouched; this
    only stops the allocator ratcheting RSS up season over season
    (P8 lane B: fresh load of a season-10 save = ~500MB RSS vs
    ~1.27GB live in the soak process). Never raises."""
    try:
        import gc as _gc
        _gc.collect()
    except Exception:
        _log.debug("gc.collect failed", exc_info=True)
    try:
        import ctypes as _ct
        _ct.CDLL("libc.so.6").malloc_trim(0)  # glibc only
    except Exception:
        # Windows: pymalloc arenas release when empty; caps below
        _log.debug("malloc_trim unavailable (non-glibc)", exc_info=True)
              # are what keep fragmentation (and RSS) bounded there.


def _career_noop(*a, **k):
    """Module-level no-op for the headless career shim. Must NOT be a
    closure: a local function on career.board/profile made the live
    graph unpicklable (plain-data sweep, playtest 2026-12-24)."""
    return None


class GameManager(MultiplayerMixin):
    # ~1.2 seasons of games (1,344 regular + ~105 playoff score
    # rows): current season always fully retained, prior season
    # rolls off. Was 4,000 (~3 seasons, 4,040-4,268 retained in the
    # P8 soaks) -- score rows + date/matchup indexes were pure
    # retention weight; season history lives in league_history /
    # player season_history, not here.
    RESULTS_HISTORY_CAP = 1600
    # Heavy per-game detail (game_stats/event_log/toi/fatigue/lines,
    # ~13KB raw/result) kept only for the most recent results --
    # replay window. Older results keep score/teams/three_stars.
    RESULTS_DETAIL_KEEP = 256
    RESULTS_TRIM_BATCH = 500
    NEWS_HISTORY_CAP = 1000
    NEWS_TRIM_BATCH = 200
    # Lane B RSS caps (monthly prune): append-only logs with no
    # almanac reader. practice_history had NO readers at all and grew
    # ~40 entries/team/season forever (392/team by season 10);
    # trade listings kept every closed listing ever (2,485 by S10,
    # 13.8MB) though only open ones are read; the anti-flip
    # trade_ledger is only ever read for the current season.
    PRACTICE_HISTORY_KEEP = 60
    CLOSED_LISTINGS_KEEP = 200
    """Manages the overall game state, including setup and season progression."""

    def __init__(self, league_name="EHM Clone Hockey League"):
        self.league = League(league_name)
        self.league.set_game_manager(self)  # Set reference for database access
        self.scoring_rate = 1.0  # Dec23 scoring slider, league rule
        try:
            from scoring_balance import resolve_scoring_rate, set_active_scoring_rate
            import json as _json, os as _os
            _settings = {}
            try:
                import user_paths as _up
                with open(_up.settings_path()) as _fh:
                    _settings = _json.load(_fh)
            except Exception:
                _settings = {}
            self.scoring_rate = resolve_scoring_rate(_settings)
            self.league.scoring_rate = self.scoring_rate
            set_active_scoring_rate(self.scoring_rate)
        except Exception:
            try:
                self.league.scoring_rate = 1.0
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        self.user_team = None
        self.startup_settings = None
        # Career RNG seed (rng_state.py): set by apply_startup_settings
        # (settings seed or generated entropy seed) or by save load.
        # The global random stream it seeds is persisted in saves.
        self.rng_seed = None
        # Item 7: set when the human club still needs its mandatory
        # captaincy choice but no display exists to ask (headless new-game
        # setup). The GUI raises the blocker on startup and clears it.
        self._captaincy_choice_pending = False

        # New-game setup options (filled by apply_startup_settings)
        self.fog_of_war = True
        self.sim_detail = {}
        self.user_league = 'NHL'
        self.gm_name = 'General Manager'

        # Active training programs (player_id -> dict with focus, intensity,
        # assigned game-date, player_name). Owned here so they persist in
        # saves; mirrored into enhanced_practice_system.ACTIVE_TRAINING_PROGRAMS
        # for the Development Center window.
        self.training_programs = {}

        # Game calendar date. The GUI syncs its own current_date here on
        # startup; default keeps headless/engine paths working.
        self.current_date = START_DATE
        # News log for league stories
        self.news_log = [{'date': self.current_date,
                          'story': "Welcome to the new season!"}]
        # Waiver wire and trade block (game state, not UI state)
        self.waiver_list = []
        self.trade_block = []
        # Completed game results for viewing (ported from HockeyManagerGUI).
        # Initialized here so headless/native paths never hit AttributeError.
        self.game_results = []
        # Derived lookup indexes over game_results (rebuilt lazily)
        self._results_by_date = {}
        self._results_by_matchup = {}
        self._results_index_src = self.game_results
        # D10: reputation_system stamps everything in GAME time. Register
        # the providers once here; the module falls back to wall-clock
        # when headless/unregistered.
        try:
            import reputation_system as _rs10

            def _gm_date():
                try:
                    return self.current_date
                except Exception:
                    from datetime import date as _d
                    return _d.today()

            def _gm_games_elapsed():
                try:
                    today = self.current_date
                    played = 0
                    for _e in (getattr(self.league, "schedule", None) or []):
                        try:
                            if _e and _e[0] <= today:
                                played += 1
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # 32 clubs, 2 per game: per-team average = played / 16.
                    return played // 16
                except Exception:
                    return 0

            _rs10.register_date_provider(_gm_date)
            _rs10.register_games_provider(_gm_games_elapsed)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Initialize records system lazily to avoid blocking startup
        self._record_manager = None
        
        # Initialize AI team manager (for CPU team decisions)
        self._ai_manager = None

        # Phase 2 systems (ported from HockeyManagerGUI._initialize_phase2_systems)
        self.memory_optimizer = None
        self.lazy_manager = None
        # db_manager/database_manager are set in setup_new_game; default
        # them here so _run_phase2_maintenance (monthly) and any
        # pre-setup/load path don't AttributeError on the alias.
        self.database_manager = None
        self.db_manager = None

        # --- Attributes referenced by moved sim methods (safe defaults) ---
        self._abort_day_sim = False
        self._continue_after_bundle = False
        self._captaincy_checked_phase = None
        self._renewals_resolved_year = None
        self._season_last_game_date = None
        self._schedule_cache = {}
        self._strength_cache = {}
        self._milestone_watches = {}
        self._milestone_watch_teams = set()
        self._dev_engine = None
        self._draft_beats_posted = set()
        self._fantasy_draft_deferred = False
        self._game_day_resolution = None
        self._refresh_dashboard = False
        self._end_of_season_flag = False
        self.mp_host = None
        self.mp_client = None
        # MP event-handling state (extracted from HockeyManagerGUI, Bot #19).
        self._mp_deferred_actions = []
        self._mp_pending_ntc = {}
        self._mp_pending_offers = {}
        self._mp_gate_pending = False
        self._mp_host_ready = False
        self._mp_client_ready = False
        self._mp_advance_authorized = False
        self._mp_last_host_port = 0
        self._mp_spectator = False
        self._mp_swapped_user_team = None
        self._mp_dashboard_pending = False
        self._mp_fantasy_clock = None
        # MP fantasy draft flag (set during setup; checked by MP start).
        self.pending_fantasy_draft = False
        # UI-compat shims: HockeyManagerGUI sets these; on a bare GameManager
        # they are safe no-ops so moved methods don't AttributeError.
        self.open_windows = {}
        # Career shim: headless has no GM career object; provide safe defaults
        # so self.career.prompts_enabled and self.career.board.sacked work.
        # Includes no-op record_result/on_hired so post-game career updates
        # don't AttributeError headless (2026-10-08: sim logged
        # "'SimpleNamespace' object has no attribute 'record_result'").
        # Note: on_hired lives on career.board (call sites use
        # career.board.on_hired), not on career directly. The board attrs
        # (last_crisis, season_wins/losses/otl, expectation, confidence)
        # let the monthly board review and first-run blocks run cleanly
        # headless instead of AttributeError-ing into the outer except.
        from types import SimpleNamespace as _SN
        _noop = _career_noop
        self.career = _SN(
            prompts_enabled=False,
            board=_SN(
                sacked=False,
                record_result=_noop,
                on_hired=_noop,
                last_crisis=None,
                season_wins=0,
                season_losses=0,
                season_otl=0,
                expectation="playoffs",
                confidence=60,
                # Item 9: the shim board lacked consequence_terms, so
                # the fail-closed staff/player signing gates rejected
                # EVERY hire in headless/shim careers. Neutral terms
                # mirror BoardSystem at confidence 60.
                consequence_terms=lambda: {
                    "spending_multiplier": 1.0,
                    "approval_required": True,
                    "morale_tick": 0.0, "frozen": False},
                owner=_SN(label="Board"),
            ),
            profile=_SN(record_result=_noop),
            # Training plain-data: weekly_effects() callers (development
            # rate, weekly tick) AttributeError'd x59 headless because
            # the shim had no training at all. Neutral effects = the
            # Balanced Week defaults TrainingSystem would return.
            training=_SN(
                schedule={},
                preset_name="Balanced Week",
                weekly_effects=lambda: {
                    "development_mult": 1.0,
                    "injury_risk_mult": 1.0,
                    "morale_delta": 0,
                    "notes": [],
                },
                set_preset=_noop,
                set_unit=_noop,
            ),
            press_history=[],
            youth_history=[],
            last_intake_year=0,
            intake_preview_sent=0,
            career_start_date="",
            sack_announced=False,
        )
        self.dashboard = None  # UI shim: headless has no dashboard
        self._season_end_handled_year = None
        self.game_manager = self  # self-reference for gm.X compatibility

        # Save system: attach a GameSaveManager so the native Qt app (and
        # any headless use) can save/load. Required for MP state_provider.
        self.save_manager = None
        try:
            _GSM = importlib.import_module("save_load_system").GameSaveManager
            self.save_manager = _GSM(self)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Don't setup game immediately - wait for startup settings
        
    @property

    def ai_manager(self):
        """Lazy initialization of AI team manager"""
        if self._ai_manager is None:
            from ai_team_management import AITeamManager
            self._ai_manager = AITeamManager()
            # Attach salary cap system FIRST: strategy budgets price
            # off the live cap, and initializing before this froze
            # every budget at the $104M default era.
            try:
                cap_sys = getattr(getattr(self, 'league', None),
                                  'salary_cap_system', None)
                if cap_sys:
                    self._ai_manager.set_cap_system(
                        cap_sys, league=getattr(self, 'league', None))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Restore the AI decision cadence from the save, if any.
            _ldd = getattr(self, '_ai_last_decision_date', None)
            if _ldd is not None:
                self._ai_manager.last_decision_date = _ldd
            # Initialize strategies for all teams (excluding user team)
            if hasattr(self, 'league') and self.league.teams:
                self._ai_manager.initialize_team_strategies(self.league.teams)
        return self._ai_manager

    def get_live_cap(self) -> int:
        """Current league salary cap (grows each season). Falls back to
        the SALARY_CAP constant if no league/cap system is attached."""
        try:
            cap_sys = getattr(getattr(self, 'league', None),
                              'salary_cap_system', None)
            if cap_sys and getattr(cap_sys, 'current_cap', 0):
                return int(cap_sys.current_cap)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return SALARY_CAP
        
    @property

    def record_manager(self):
        """Lazy initialization of record manager to avoid blocking startup"""
        if self._record_manager is None:
            from nhl_records import RecordManager
            self._record_manager = RecordManager()
        return self._record_manager
        
    def apply_startup_settings(self, settings):
        """Apply settings from startup window and generate database"""
        debug_print("DEBUG: apply_startup_settings called!")
        debug_print(f"DEBUG: Settings received: {settings}")
        
        self.startup_settings = settings
        print(f"Applying startup settings: {settings}")
        # Career RNG (rng_state.py): one seeded global stream for the
        # whole career, persisted in saves so advance is reproducible
        # across processes / save-load (replay + async-MP parity).
        # Explicit settings seed wins. Headless harnesses that pre-seed
        # random keep ownership (no reseed; saves still persist the
        # stream position, so resume is exact). The GUI path generates
        # and records an entropy seed -- previously production never
        # seeded at all, so no career was ever reproducible.
        try:
            import rng_state as _rng_state
            _seed = settings.get('rng_seed', settings.get('seed'))
            if _seed is not None:
                self.rng_seed = _rng_state.seed_global(_seed)
            elif not getattr(self, '_headless_sim', False):
                self.rng_seed = _rng_state.seed_global(
                    _rng_state.new_career_seed())
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Generate database based on selected size
        database_size = settings.get('database_size', 'Small')
        print(f"Generating {database_size} database...")
        
        try:
            debug_print("DEBUG: Attempting to import progress_window...")
            # Import progress window
            DatabaseGenerationProgress = importlib.import_module("progress_window").DatabaseGenerationProgress
            debug_print("DEBUG: Progress window import successful")
            
            debug_print("DEBUG: Attempting to import database_generator...")
            # Generate the comprehensive database with progress tracking
            from database_generator import generate_database, DatabaseGenerator, DATABASE_CONFIGURATIONS
            debug_print("DEBUG: Database generator import successful")
            
            debug_print(f"DEBUG: Available database configurations: {list(DATABASE_CONFIGURATIONS.keys())}")
            
            # Always generate database regardless of existing league
            debug_print("DEBUG: Generating new database with full roster population...")
            # Show progress window during database generation
            with DatabaseGenerationProgress() as progress:
                def progress_callback(percentage, status, detail=""):
                    progress.update(percentage, status, detail)
                    debug_print(f"DEBUG: Progress - {percentage}% - {status} - {detail}")
                
                # New-game setup wizard can supply a custom DatabaseConfig
                # (league selection); otherwise use the size preset.
                # NOTE (2026-10-06): the size lookup must stay inside the else
                # branch — a supplied database_config must not require a valid
                # size key. The web launcher once passed 'Standard' here and
                # the KeyError silently fell back to a staff-less/AHL-less
                # bare league.
                db_config = settings.get('database_config')
                if db_config is not None:
                    debug_print(f"DEBUG: Using wizard database config: {db_config.name}")
                    generator = DatabaseGenerator(db_config)
                else:
                    config = DATABASE_CONFIGURATIONS[database_size]
                    debug_print(f"DEBUG: Using config: {config.name}")
                    generator = DatabaseGenerator(config)
                # Fantasy-draft starts are an even playing field: the
                # generator skips the real-life day-one cap situations so
                # the draft pool is unshaped (cap compliance is also not
                # enforced during the draft itself).
                generator.fantasy_draft_mode = settings.get('fantasy_draft', False)
                # R3 (2026-10-13): the generator's rarity gates fail loud
                # in headless mode (R1 philosophy) -- propagate the flag so
                # headless probes can never silently measure a poisoned pool.
                generator._headless_sim = getattr(self, '_headless_sim', False)
                debug_print("DEBUG: DatabaseGenerator created, starting generation...")
                self.league = generator.generate_comprehensive_database(progress_callback)
                debug_print("DEBUG: Database generation completed")
                self.league.set_game_manager(self)
                # Rebuild standings from the generated teams: generation may
                # rename/replace the template teams, leaving stale keys.
                self.league.initialize_standings()
                try:
                    from scoring_balance import (normalize_scoring_rate,
                                                 set_active_scoring_rate)
                    self.scoring_rate = normalize_scoring_rate(
                        settings.get('scoring_rate', self.scoring_rate))
                    self.league.scoring_rate = self.scoring_rate
                    set_active_scoring_rate(self.scoring_rate)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

                # New-game wizard options (stored for the session)
                self.fog_of_war = settings.get('fog_of_war', True)
                self.sim_detail = settings.get('sim_detail', {}) or {}
                # Playoff seeding format (setup-only; lives on the league so
                # the bracket and save/load both read one source of truth).
                try:
                    _pf = settings.get('playoff_format', 'divisional')
                    self.league.playoff_format = (
                        _pf if _pf in ("divisional", "conference")
                        else "divisional")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    import gm_difficulty as _gmd
                    self.gm_difficulty = _gmd.stamp(
                        self.league, settings.get('gm_difficulty', 'Normal'))
                except Exception:
                    self.gm_difficulty = 'Normal'
                self.user_league = settings.get('user_league', 'NHL')
                self.gm_name = settings.get('gm_name', 'General Manager')
                try:
                    import scouting_profiles
                    scouting_profiles.FOG_OF_WAR_OVERRIDE = self.fog_of_war
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                
                # Initialize draft picks for all teams
                print("Initializing draft picks for all teams...")
                self.league.initialize_all_draft_picks()
                print("Draft picks initialized!")

                # Real-life cap finances: seed each club's actual 2026-27
                # dead-cap penalties (buyouts + retained salary + bonus
                # overages), unless the user chose "start without cap
                # penalties". Only for 2026-27 starts -- the research is
                # season-specific. Fantasy-draft starts skip the seeding
                # entirely: the draft assumes cap rules (the $104M ceiling
                # still applies after) but not cap penalties, so every
                # club begins on an even playing field.
                try:
                    import real_cap_data
                    season_yr = getattr(self.league, 'season_year', 2026)
                    if settings.get('start_without_cap_penalties', False):
                        real_cap_data.clear_dead_cap(self.league)
                        print("Cap penalties cleared (start without cap penalties).")
                    elif not real_cap_data.should_seed_dead_cap(season_yr, settings):
                        print("Cap penalties not seeded for this start "
                              "(fantasy draft: cap rules apply, penalties don't).")
                    else:
                        n = real_cap_data.seed_real_dead_cap(self.league)
                        print(f"Seeded real-life dead-cap penalties for {n} teams.")
                except Exception as e:
                    print(f"Dead-cap seeding skipped: {e}")
                # Real-life trade protection: stamp actual 2026-27 NTC/NMC/
                # M-NTC clauses onto matching players (only when the player
                # is on the listed team -- real-life moves never leak stale
                # clauses into the game).
                try:
                    import real_ntc_data
                    if getattr(self.league, 'season_year', 2026) == real_ntc_data.SEASON:
                        n = real_ntc_data.seed_real_clauses(self.league)
                        print(f"Seeded real-life trade clauses for {n} players.")
                except Exception as e:
                    print(f"Trade-clause seeding skipped: {e}")
                # Day-1 cap guarantee, re-run after dead-cap seeding: real
                # buyouts/retained salary land after generation and can tip a
                # borderline roster over the cap (which would fire the
                # cap-compliance Continue blocker before day one).
                try:
                    from database_generator import DatabaseGenerator
                    DatabaseGenerator._enforce_nhl_cap_compliance(
                        getattr(self.league, 'teams', []) or [])
                except Exception as e:
                    print(f"Cap-compliance pass skipped: {e}")
            
            # Apply comprehensive game settings
            debug_print("DEBUG: Applying game settings...")
            self.apply_all_game_settings(settings)
            debug_print("DEBUG: Game settings applied successfully")
            
            # Handle fantasy draft if enabled
            _fd = settings.get('fantasy_draft', False)
            if _fd:
                print("Fantasy draft enabled - will start after game loads...")
                # Set the flag now; the GUI starts the draft once fully loaded
                # (the inbox isn't ready during apply_startup_settings).
                self.pending_fantasy_draft = True
                self._fantasy_draft_deferred = True
            
            # Generate league schedule
            print("Generating league schedule...")
            if hasattr(self.league, 'generate_schedule'):
                self.league.generate_schedule()
            
            # Rivalry lifecycle: seed the regional feuds (Battle of
            # Alberta, Original Six bad blood, ...) for a brand-new
            # league. Guarded: existing saves keep their lived-in state.
            try:
                self._seed_regional_rivalries()
            except Exception as e:
                print(f"Regional rivalry seeding skipped: {e}")

            print(f"Database generation complete! {len(self.league.get_all_players())} total players.")
            print(f"Teams with players: {len([t for t in self.league.teams if len(t.roster) > 0])}")
            print(f"Teams with staff: {len([t for t in self.league.teams if len(t.staff) > 0])}")
            
        except Exception as e:
            print(f"Error generating database: {e}")
            import traceback
            traceback.print_exc()
            # R1 (2026-10-13): headless mode FAILS LOUD instead of falling
            # back. The legacy fallback below has NO rarity gates (the 2%
            # elite gate and top-8-at-95+ normalization are bypassed), and
            # headless sims never read stdout — so the banner would be
            # invisible there and every downstream realism probe (R2-R4)
            # would silently measure the wrong pool. An interactive user
            # still gets the banner + legacy fallback (a degraded game
            # beats no game when a human is watching).
            if getattr(self, '_headless_sim', False):
                print("!" * 78)
                print("!!! HEADLESS: gated DB generation failed -- refusing legacy fallback !!!")
                print(f"!!! Cause: {type(e).__name__}: {e}")
                print("!" * 78)
                raise
            # LOUD fallback warning: the legacy path below (setup_new_game ->
            # initialize_game_database) has NO generational rarity gates, so
            # elite players will be vastly overrepresented. This must never
            # happen silently (e.g. a headless TclError from the progress
            # window once caused exactly that).
            print("!" * 78)
            print("!!! FALLING BACK TO LEGACY UNGATED DATABASE GENERATOR !!!")
            print("!!! Rarity gates (2% elite gate, top-8-at-95+ normalization) are BYPASSED.")
            print("!!! Draft pools from this league will have inflated talent.")
            print(f"!!! Cause: {type(e).__name__}: {e}")
            print("!" * 78)
            debug_print("DEBUG: Falling back to old system...")
            
            # Initialize a basic league if none exists
            if not hasattr(self, 'league') or self.league is None:
                debug_print("DEBUG: Creating basic league structure...")
                from game_classes import League
                self.league = League("NHL")
                # Add basic NHL teams
                from nhl_teams import NHL_TEAMS
                from game_classes import Team
                for team_name in NHL_TEAMS:
                    team = Team(team_name=team_name, city=team_name.split()[-1])
                    self.league.add_team(team)
                debug_print(f"DEBUG: Created {len(self.league.teams)} basic teams")
                
                # Initialize draft picks for basic teams
                self.league.initialize_all_draft_picks()
                print("Draft picks initialized for basic teams!")
            
            # Fallback to old system
            self.setup_new_game()
    
    def apply_game_difficulty(self, difficulty):
        """Apply difficulty settings to game mechanics"""
        if difficulty == "Rookie":
            self.salary_cap_enforcement = 0.8  # Relaxed cap enforcement
            self.trade_difficulty = 0.7
            self.injury_frequency = 0.5
        elif difficulty == "Normal":
            self.salary_cap_enforcement = 1.0
            self.trade_difficulty = 1.0
            self.injury_frequency = 1.0
        elif difficulty == "Veteran":
            self.salary_cap_enforcement = 1.2
            self.trade_difficulty = 1.3
            self.injury_frequency = 1.2
        elif difficulty == "Legend":
            self.salary_cap_enforcement = 1.5
            self.trade_difficulty = 1.5
            self.injury_frequency = 1.5
    
    def configure_season_length(self, season_length):
        """Configure the number of games in the season"""
        _sl = (season_length or "").lower()
        if "20 games" in _sl:
            self.games_per_season = 20
        elif "41 games" in _sl:
            self.games_per_season = 41
        else:
            self.games_per_season = 84
            
        print(f"Season configured for {self.games_per_season} games")
    
    
    def conduct_fantasy_draft(self):
        """Conduct a serpentine fantasy draft (headless).

        Drives the LIVE FantasyDraftManager path headlessly: every club
        (including the user's) drafts via make_ai_pick -- the same smart
        value / age / needs / cap-pressure scoring the interactive draft
        uses -- with make_pick committing and assign_drafted_player placing
        each pick (23-man NHL cap, overflow to AHL / prospects). Finishes
        with normalize_post_draft_rosters (2-3 goalies, position floors)
        and clears pending_fantasy_draft, mirroring complete_draft.

        Undrafted players become free agents, exactly like the live path's
        leftover pool.

        Why not the old inline serpentine loop: it sorted purely by
        overall with no cap awareness, no roster cap and no round limit,
        producing 51-man NHL rosters at $160M+ payrolls -- breaking the
        23-man roster limit, the 50-contract SPC limit (blocking all
        signings), and the salary-floor auto-resolve.
        """
        print("Starting Fantasy Draft...")

        # Collect all NHL players from all teams
        all_nhl_players = []
        nhl_teams = [team for team in self.league.teams
                     if team.league_name == "National Hockey League"]

        for team in nhl_teams:
            all_nhl_players.extend(team.roster)
            all_nhl_players.extend(team.ahl_roster)
            all_nhl_players.extend(team.prospects)

            # Clear team rosters
            team.roster.clear()
            team.ahl_roster.clear()
            team.prospects.clear()

        print(f"Collected {len(all_nhl_players)} players for fantasy draft")

        FantasyDraftManager = importlib.import_module("fantasy_draft").FantasyDraftManager
        mgr = FantasyDraftManager(nhl_teams, all_nhl_players)
        # Propagate the game's salary-cap setting into the draft config so
        # the cap/floor guards respect it (the default config always has it
        # enabled, which would make the guards fire even with the cap off).
        try:
            mgr.config.salary_cap_enabled = bool(
                getattr(self, 'salary_cap_enabled', True))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # League-owned, like the live path (get_fantasy_draft_manager
        # reads it back).
        try:
            self.league.fantasy_draft_manager = mgr
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # --- Cap guard (headless draft only) ---
        # make_ai_pick's cap pressure is intentionally soft (max -3
        # adjustment -- OVR dominance by design). Headless, that produces
        # $160M+ payrolls no auto-resolve can fix. A real cap-league GM
        # does not draft $57M over the cap, so neither do we: when the AI's
        # pick would blow the cap, take the best affordable alternative.
        # Goalies are exempt while the club still needs its first two
        # (mirrors the inelastic-need rule in calculate_player_draft_value).
        try:
            _cap_limit = int(getattr(self.league, "salary_cap", 0) or 0)
        except Exception:
            _cap_limit = 0
        if not _cap_limit:
            _cap_limit = 104_000_000
        _CAP_TOLERANCE = 2_000_000

        def _committed(team):
            # AAV-based, not mgr._committed_cap (which sums salary only
            # and misses signing bonuses -- the real cap charge).
            try:
                return sum(_salary(p) for p in mgr._team_drafted_players(team))
            except Exception:
                return 0.0

        def _salary(p):
            # AAV: salary + signing bonus, matching
            # salary_cap_system._contract_aav (the real cap charge).
            # Using salary alone blinded the guard to ~50% of the hit.
            try:
                c = getattr(p, "contract", None)
                if c is None:
                    return 0.0
                hit = float(getattr(c, "salary", 0) or 0)
                hit += float(getattr(c, "signing_bonus", 0) or 0)
                hit -= float(getattr(p, "retained_amount", 0) or 0)
                return max(0.0, hit)
            except Exception:
                return 0.0

        def _is_goalie(p):
            from position_utils import is_goalie as _shared_is_goalie
            return _shared_is_goalie(p)

        def _goalies_drafted(team):
            try:
                return sum(1 for p in mgr._team_drafted_players(team)
                           if _is_goalie(p))
            except Exception:
                return 2

        def _cap_guard(team, player, round_num):
            # Return player if affordable, else the best affordable
            # alternative. Never raises; falls back to the original pick.
            try:
                try:
                    if not getattr(mgr.config, 'salary_cap_enabled', True):
                        return player
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if _is_goalie(player) and _goalies_drafted(team) < 2:
                    return player
                if _committed(team) + _salary(player) <= _cap_limit + _CAP_TOLERANCE:
                    return player
                try:
                    avail = mgr.get_available_players()
                except Exception:
                    return player
                best, best_score = None, None
                cheapest, cheapest_sal = None, None
                for cand in avail:
                    try:
                        sal = _salary(cand)
                    except Exception:
                        continue
                    if cheapest is None or sal < cheapest_sal:
                        cheapest, cheapest_sal = cand, sal
                    if _committed(team) + sal > _cap_limit + _CAP_TOLERANCE:
                        continue
                    if _is_goalie(cand) and _goalies_drafted(team) < 2:
                        return cand
                    try:
                        score = mgr.calculate_player_draft_value(
                            cand, team, round_num)
                    except Exception:
                        continue
                    if best_score is None or score > best_score:
                        best, best_score = cand, score
                if best is not None:
                    return best
                return cheapest if cheapest is not None else player
            except Exception:
                return player

        # --- Salary-floor guard (headless draft only) ---
        # Mirror of _cap_guard: the headless draft must not produce a
        # sub-floor roster. The AI draft valuation has ceiling pressure
        # but no floor pressure, so a value-drafting club can assemble a
        # $57.3M roster against a $78M floor (2026-10-12: day-1
        # perma-freeze). The floor auto-action does run in that state --
        # the incident moved payroll from $57.33M to $67.13M over the
        # stuck days -- but it plateaus: the post-draft FA pool is
        # leftovers, the sign/upgrade loop is bounded (5 upgrades + 12
        # iterations), and the 50-contract gate is hard. A multi-million
        # gap cannot be relied on to close from leftovers, and the floor
        # is a hard day-advance gate -- a human drafter faces the same
        # thin pool and hard gate. This is a game-logic hole, not a
        # bot-logic hole.
        try:
            from salary_cap_system import SALARY_CAP_FLOOR as _SCF
            _floor_limit = int(_SCF or 0)
        except Exception:
            _floor_limit = 0
        if not _floor_limit:
            _floor_limit = 78_000_000
        # Post-draft normalization keeps best-23 by OVR with position
        # floors (2-3 G, 4C/6W/7D), and the hard gate measures that
        # roster's cap charge -- so the guard ranks by OVR too and sums
        # those players' salaries (optimizing salary-top-23 instead would
        # systematically overstate for value-drafting clubs that
        # accumulate high-OVR/low-salary players). Buried one-way deals
        # shave the burial exemption, so guard to floor + margin, not the
        # bare floor. The real gate (total_cap_charge = NHL roster AAV +
        # buried AHL one-way charges + dead cap) usually reads higher
        # than this guard's pure-salary projection, but forced position-
        # floor swaps can displace a higher-paid player for a cheaper
        # one -- that is why the margin exists and why it must be proven
        # by test, not asserted here. Margin is $1M: the OVR-based
        # projection models the gate accurately, so only the burial shave
        # needs cover (was $4M for the old salary-top-23 projection).
        _FLOOR_MARGIN = 1_000_000
        _floor_target = _floor_limit + _FLOOR_MARGIN
        # Depth fill rate: $3M (not the valuation model's $4.5M). The AI
        # drafts for value (cheap high-OVR players), so assuming $4.5M per
        # unfilled slot lets the guard sleep through the early/mid draft
        # while the team accumulates cheap players -- by the late draft the
        # expensive players are gone and it's too late. $3M forces earlier
        # intervention when high-salary candidates are still available.
        _FLOOR_FILL_RATE = 3_000_000
        _FLOOR_CORE = 23

        def _floor_guard(team, player, round_num):
            # Return player if the team's projected post-draft NHL payroll
            # clears the floor target; else the best-valued alternative
            # that clears it, or the biggest improvement available.
            # Never raises; falls back to the original pick.
            try:
                try:
                    if not getattr(mgr.config, 'salary_cap_enabled', True):
                        return player
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Inelastic need (mirror of _cap_guard): a club with fewer
                # than 2 goalies drafted MUST keep its goalie pick -- real
                # GMs don't skip the position to chase the floor (they
                # manage the floor elsewhere).
                try:
                    if _is_goalie(player) and _goalies_drafted(team) < 2:
                        return player
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Project the post-normalization NHL payroll. The normalizer
                # keeps best-23 by OVR (not salary), and the hard gate
                # measures that roster's cap charge -- so rank by OVR here,
                # then sum salaries. (Salary-top-23 systematically overstates
                # for value-drafting clubs that accumulate high-OVR/low-
                # salary players; the guard must optimize what the gate
                # actually measures.)
                def _ovr(p):
                    try:
                        return float(p.overall_rating())
                    except Exception:
                        return 0.0
                try:
                    _drafted = list(mgr._team_drafted_players(team) or [])
                except Exception:
                    _drafted = []
                try:
                    _ranked = sorted(_drafted + [player],
                                    key=_ovr, reverse=True)[:_FLOOR_CORE]
                    _r23_sal = sum(_salary(p) for p in _ranked)
                except Exception:
                    _ranked, _r23_sal = [], 0.0
                slots_to_fill = max(0, _FLOOR_CORE - len(_ranked))
                projected = _r23_sal + _FLOOR_FILL_RATE * slots_to_fill
                if projected >= _floor_target:
                    return player
                try:
                    avail = mgr.get_available_players()
                except Exception:
                    return player
                # Hoist loop invariants: the organization's committed payroll
                # (the cap guard's basis) and the drafted goalie count.
                try:
                    _committed_now = _committed(team)
                except Exception:
                    _committed_now = 0.0
                try:
                    _g_drafted = _goalies_drafted(team)
                except Exception:
                    _g_drafted = 0
                best_clear, best_clear_key = None, None
                best_effort, best_effort_proj = None, -1.0
                for cand in avail:
                    try:
                        csal = _salary(cand)
                    except Exception:
                        continue
                    # Ceiling composition: skip candidates whose AAV would
                    # push committed payroll over the cap. (Late draft: the
                    # 40-man committed can sit near the cap while the top-23
                    # projection is under the floor -- without this, a floor
                    # substitute reintroduces the over-cap rosters the cap
                    # guard was built to kill.)
                    if (_committed_now + csal
                            > _cap_limit + _CAP_TOLERANCE):
                        continue
                    # Don't hoard goalies chasing salary (the post-draft
                    # normalizer fixes roster shape anyway).
                    if _is_goalie(cand) and _g_drafted >= 3:
                        continue
                    # OVR-based projection with this candidate: rank by OVR
                    # (what the normalizer keeps), sum salaries (what the
                    # gate measures).
                    try:
                        _c_ranked = sorted(
                            _drafted + [cand],
                            key=_ovr, reverse=True)[:_FLOOR_CORE]
                        _c_sal = sum(_salary(p) for p in _c_ranked)
                    except Exception:
                        continue
                    cand_slots = max(0, _FLOOR_CORE - len(_c_ranked))
                    proj_c = _c_sal + _FLOOR_FILL_RATE * cand_slots
                    try:
                        score = mgr.calculate_player_draft_value(
                            cand, team, round_num)
                    except Exception:
                        continue
                    if proj_c >= _floor_target:
                        key = (score, csal)
                        if best_clear_key is None or key > best_clear_key:
                            best_clear, best_clear_key = cand, key
                    elif proj_c > best_effort_proj:
                        best_effort, best_effort_proj = cand, proj_c
                if best_clear is not None:
                    return best_clear
                if (best_effort is not None
                        and best_effort_proj > projected):
                    return best_effort
                return player
            except Exception:
                return player

        _picks = 0
        while not mgr.is_draft_complete():
            pick = mgr.get_current_pick()
            if pick is None:
                break
            try:
                player = mgr.make_ai_pick(pick.team)
            except Exception:
                player = None
            if player is None:
                break
            try:
                _rn = getattr(pick, "round_num", 1)
            except Exception:
                _rn = 1
            player = _cap_guard(pick.team, player, _rn)
            player = _floor_guard(pick.team, player, _rn)
            try:
                ok = mgr.make_pick(player)
            except Exception:
                ok = False
            if not ok:
                break
            try:
                mgr.assign_drafted_player(pick.team, player)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            _picks += 1
            if _picks % 320 == 0:
                print(f"  ... {_picks} picks made")

        # Undrafted players become free agents -- not everyone gets picked.
        try:
            _drafted_ids = {pk.player.id for pk in (mgr.draft_picks or [])
                            if getattr(pk, "player", None) is not None}
        except Exception:
            _drafted_ids = set()
        _fa = 0
        for player in all_nhl_players:
            try:
                if getattr(player, "id", None) not in _drafted_ids:
                    player.team_name = "Free Agent"
                    _fa += 1
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

        print(f"Fantasy draft complete! {_picks} picks made, "
              f"{_fa} players become free agents")

        # Post-draft soundness pass: the same normalizer the live path runs
        # in complete_draft -- 2-3 goalies, position floors (4C/6W/7D),
        # best 23 on the NHL roster, leftovers to AHL / prospects.
        try:
            mgr.normalize_post_draft_rosters()
            mgr.enforce_salary_floor()
        except Exception as e:
            print(f"Roster normalization unavailable (non-fatal): {e}")

        # The draft is complete: clear the pending flag so the calendar can
        # advance, and release the league-owned session so a later draft
        # starts clean (mirrors complete_draft's cleanup).
        self.pending_fantasy_draft = False
        self._fantasy_draft_deferred = False
        try:
            self.league.fantasy_draft_manager = None
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        print("Fantasy draft news: A historic fantasy draft has been completed!")
        print(f"All {_picks} drafted players have been redistributed "
              f"among the {len(nhl_teams)} teams using a serpentine draft format.")

        # Draft recap (additive only): persist the full round-by-round
        # recap of this draft for the draft recap screen + inbox.
        # Never touches pick logic; guarded so a recap failure can't
        # break the draft.
        try:
            from draft_recap import build_fantasy_draft_recap
            build_fantasy_draft_recap(self.league, mgr)
        except Exception as _e:
            print(f"Draft recap unavailable (non-fatal): {_e}")

    def start_interactive_fantasy_draft(self):
        """Start the interactive fantasy draft system"""
        print("Initializing interactive fantasy draft system...")
        
        # Set flag for delayed draft start
        self.pending_fantasy_draft = True
        
        # Add fantasy draft notification to user's inbox
        self.add_fantasy_draft_inbox_message()
        
        print("Fantasy draft notification added to inbox. Check your messages to begin the draft!")
    
    def apply_all_game_settings(self, settings):
        """Apply all comprehensive game settings from startup window"""
        print("Applying comprehensive game settings...")
        
        # Set user team first so inbox messages work properly
        selected_team_name = settings.get('selected_team')
        debug_print(f"DEBUG apply_all_game_settings: selected_team_name = '{selected_team_name}'")
        if selected_team_name and hasattr(self, 'league') and self.league:
            debug_print(f"DEBUG: Looking for team in {len(self.league.teams)} teams...")
            team_found = False
            for team in self.league.teams:
                debug_print(f"DEBUG: Checking team '{team.team_name}' == '{selected_team_name}'")
                if team.team_name == selected_team_name:
                    self.user_team = team
                    for _t in self.league.teams:
                        _t.is_user_team = _t is team
                    team_found = True
                    print(f"User team set to: {selected_team_name}")
                    break
            if not team_found:
                print(f"WARNING: Could not find team '{selected_team_name}' in league teams!")
            else:
                # Item 7 follow-up: the human club's letters must be the
                # user's choice, never inherited auto-repair.
                self._claim_user_team_captaincy(self.user_team)
                # Pre-season coach expectations meeting (new save): the user
                # club arms its season meeting; every AI club resolves its
                # meeting immediately. Defers while a fantasy draft is
                # pending (startup_settings check -- the draft completion
                # re-arms with real rosters). Guarded and idempotent.
                try:
                    from coach_season_meeting import on_new_save
                    on_new_save(self, self.user_team)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        else:
            debug_print(f"DEBUG: No team to set - selected_team_name={selected_team_name}, has league={hasattr(self, 'league') and self.league is not None}")
        
        # Basic game settings
        self.apply_game_difficulty(settings.get('difficulty', 'Normal'))
        self.configure_season_length(settings.get('season_length', 'Full Season (84 games)'))
        
        # Financial and realism settings
        self.financial_realism_enabled = settings.get('financial_realism', True)
        self.salary_cap_enabled = settings.get('salary_cap', True)
        
        # Player development and trades
        self.rookie_development_rate = self.get_development_rate(settings.get('rookie_development', 'Realistic'))
        self.trade_difficulty_modifier = self.get_trade_difficulty_modifier(settings.get('trade_difficulty', 'Realistic'))
        
        # System toggles
        self.injuries_enabled = settings.get('injuries_enabled', True)
        self.trades_enabled = settings.get('trades_enabled', True)
        self.draft_enabled = settings.get('draft_enabled', True)
        self.playoffs_enabled = settings.get('playoffs', True)
        
        # Advanced systems
        self.morale_system_enabled = settings.get('morale_system', True)
        self.player_personalities_enabled = settings.get('player_personalities', True)
        self.media_pressure_enabled = settings.get('media_pressure', True)
        # No composite ratings displayed anywhere (Caleb, 2026-12-30).
        # The sim still uses composites internally; any legacy/hand-
        # edited setting asking to show them is ignored.
        self.show_composite_ratings = False
        
        # Media System Configuration
        media_engagement = settings.get('media_engagement', 'Standard')
        if hasattr(self, 'media_system'):
            self.media_system.set_engagement_level(media_engagement)
        
        # Season configuration
        self.season_start_type = settings.get('season_start', 'Regular Season Start')
        
        # Apply settings to game mechanics
        self.configure_game_mechanics()
        
        print("Game settings applied successfully!")
        
    def get_development_rate(self, setting):
        """Convert development setting to rate multiplier"""
        rates = {
            'Accelerated': 1.5,
            'Realistic': 1.0,
            'Slow': 0.7
        }
        return rates.get(setting, 1.0)
        
    def get_trade_difficulty_modifier(self, setting):
        """Convert trade difficulty setting to modifier"""
        modifiers = {
            'Easy': 0.7,
            'Realistic': 1.0,
            'Hard': 1.3,
            'Very Hard': 1.6
        }
        return modifiers.get(setting, 1.0)
        
    def configure_game_mechanics(self):
        """Configure game mechanics based on settings"""
        # Apply salary cap settings
        if hasattr(self, 'league') and self.league.teams:
            for team in self.league.teams:
                if team.league_name == "National Hockey League":
                    if self.salary_cap_enabled:
                        team.salary_cap = 104000000  # Standard NHL cap (2026-27)
                    else:
                        team.salary_cap = 999999999  # Effectively unlimited
        
        # Configure injury system
        if hasattr(self, 'injury_frequency'):
            if not self.injuries_enabled:
                self.injury_frequency = 0.0
                
        # Configure trade system
        if hasattr(self, 'trade_difficulty'):
            self.trade_difficulty *= self.trade_difficulty_modifier
            
        print("Game mechanics configured based on settings")
    
    def add_fantasy_draft_inbox_message(self):
        """Add a fantasy draft notification message to the user's inbox"""
        if not self.user_team:
            return
            
        from game_classes import EmailMessage
        from datetime import date
        
        # Create the fantasy draft email
        draft_email = EmailMessage(
            sender="NHL Commissioner",
            sender_type="League",
            subject="🏒 FANTASY DRAFT - Ready to Begin!",
            content="""Dear General Manager,

The NHL is pleased to announce that a Fantasy Draft has been scheduled for your league!

In this special draft, ALL NHL players will be redistributed among the 32 teams using a fair serpentine draft format. This is your chance to build your dream team from scratch!

DRAFT DETAILS:
• 25 rounds of drafting
• Serpentine format (draft order reverses each round) 
• All current NHL players available
• Players assigned to appropriate rosters based on ratings

To begin the Fantasy Draft, simply click the "START DRAFT" button below or access it through the Transactions menu.

Good luck building your championship roster!

Sincerely,
NHL League Office""",
            date_sent=date.today(),
            is_important=True,
            is_urgent=True,
            category="League",
            priority=4,  # Urgent
            requires_response=True,
            response_deadline=None
        )
        
        # Add to user team's inbox
        self.user_team.inbox.add_message(draft_email)
        print(f"Fantasy draft message added to {self.user_team.team_name} inbox")

    def _seed_regional_rivalries(self):
        """Seed regional rivalries for a brand-new league.

        Guarded so existing saves keep their lived-in state: only runs
        when the league's rivalry ledger is empty. Idempotent -- the
        underlying add is merge-by-max, so a double call can't duplicate.
        """
        league = getattr(self, "league", None)
        if league is None:
            return
        rivs = getattr(league, "rivalries", None)
        if not isinstance(rivs, list) or rivs:
            return
        teams = list(getattr(league, "teams", []) or [])
        if not teams:
            return
        try:
            from reputation_system import seed_regional_rivalries
            n = seed_regional_rivalries(rivs, teams)
            if n:
                print(f"Seeded {n} regional rivalries.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # P9 day-one variance: condition seeds with the rivalries, on
        # the same brand-new-league guard (empty ledger), so a loaded
        # save's lived-in bodies are never re-seeded.
        try:
            from condition_system import seed_day_one_condition
            players = []
            for t in teams:
                players.extend(getattr(t, "roster", []) or [])
            m = seed_day_one_condition(players)
            if m:
                print(f"Seeded day-one condition for {m} players.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Day-one GM respect variance, same brand-new-league guard:
        # without it every GM pair reads 50/Cordial on day one.
        # Deterministic from the career seed; records persist in the
        # rivalry ledger wholesale, old saves never reach here.
        try:
            from reputation_system import seed_gm_respect
            n = seed_gm_respect(rivs, teams,
                                seed=getattr(self, "rng_seed", None))
            if n:
                print(f"Seeded GM respect for {n} GM pairs.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def setup_new_game(self):
        """Initializes a new game world with teams, players, and staff using the comprehensive database system."""
        print("Setting up a new game with comprehensive player database...")
        
        # Initialize the comprehensive database system
        if initialize_game_database is None:
            raise RuntimeError(
                "database_manager module not available -- cannot set up new game")
        self.database_manager = initialize_game_database(
            self.league.teams, league=self.league)  # S1-1: no re-populate
        self.db_manager = self.database_manager  # alias (O-7: some code uses db_manager)

        # P-5 is handled at creation time by name_safety (star-surname
        # filter in the name generators) -- no post-hoc scrub: there is no
        # real/fictional flag, so a scrub could not tell a generated
        # "Mikko Rantanen" from the real one.
        
        # Initialize media system
        if MediaSystem is not None:
            self.media_system = MediaSystem(self)
        else:
            self.media_system = None
        
        # Club finances (Item 4): every club gets its market, arena,
        # sponsorship, board budgets and (AI) opening prices before
        # opening night. Guarded -- never blocks setup.
        try:
            import club_finances as _cf_setup
            _cf_setup.ensure_league_finances(self.league)
        except Exception as _cf_se:
            print(f"⚠️ Club finances setup skipped: {_cf_se}")

        # Generate league schedule
        self.league.generate_schedule()
        # Legacy events: stamp the Winter Classic + Stadium Series onto
        # chosen regular-season home games (no 83rd game is added).
        try:
            import outdoor_games as _og
            _og.schedule_outdoor_games(self.league)
        except Exception as e:
            print(f"⚠️ Outdoor-game scheduling skipped: {e}")

        # New-save realism (Muck 2026-10-02; camp-start 2026-10-04):
        # run training camp (Sep 12-30) during setup and start the game
        # September 15 -- camp ratings, camp storylines, and camp invites
        # (bubble players pushing rosters over 23) are in place, while
        # preseason exhibitions stay on the schedule for the player to
        # play through. Never blocks setup on failure.
        try:
            import save_realism as _sr
            _sr.simulate_camp_and_preseason(self)
        except Exception as e:
            print(f"⚠️ Camp/preseason sim skipped: {e}")
        
        # Initialize all teams with 0 season records for new season start
        print("Initializing clean season records...")
        for team in self.league.teams:
            if team.league_name == "National Hockey League":  # Only for NHL teams
                # Reset all season stats to 0 for new season
                team.wins = 0
                team.losses = 0
                team.ot_losses = 0
                # Note: points is calculated from wins/losses/ot_losses, no need to set directly
                team.goals_for = 0
                team.goals_against = 0
                team.games_played = 0
        print("Clean season records initialized for NHL teams")

        # NHL Rule 6.1: every club must have 1C+2As before opening night.
        # Setup does NOT enforce this -- the game starts at preseason and
        # the phase check (first preseason + first regular-season game day)
        # handles it. AI clubs get silent auto-repair here so they're valid
        # from day one; the human club is left alone (no blocker at setup)
        # and will be prompted during preseason.
        for team in self.league.teams:
            if team.league_name == "National Hockey League":
                try:
                    if team is not getattr(self, "user_team", None):
                        self._ensure_captaincy(team)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

        # Real-life jersey retirement ceremonies, staged in the first
        # season on the real month/day (Dec 1 / Jan 30 / Feb 24). Absolute
        # dates anchored to the inaugural season_year, persisted on the
        # league so the rafters match reality whenever the game is started.
        try:
            import immortality as _im_sched
            self.league.ceremony_schedule = _im_sched.ceremony_schedule_for(
                getattr(self.league, "season_year", 2026))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Set draft prospects from database manager -- only when the
        # generator didn't already seed a class (S1-1: never clobber).
        if not getattr(self.league, 'draft_prospects', None):
            self.league.draft_prospects = self.database_manager.draft_eligibles
        # Lane E UX gate: seed the canonical FA pool the same way.
        # league.free_agents stayed empty on fresh careers (the pool
        # lived only in database_manager), so the Free Agents screen
        # showed 0 players and the salary-floor blocker's "sign free
        # agents" route dead-ended on an empty market.
        if not getattr(self.league, 'free_agents', None):
            try:
                self.league.free_agents = list(
                    self.database_manager.get_free_agents())
            except Exception as e:
                print(f"Free-agent pool seeding skipped: {e}")
        
        # Check for position-specific attributes system
        try:
            from position_specific_attributes import Player as PlayerV2, convert_to_v2
            self.has_position_specific_attributes = True
            self.PlayerV2 = PlayerV2
            self.convert_to_v2 = convert_to_v2
        except ImportError:
            self.has_position_specific_attributes = False
            
        # Day-one cap guarantee AFTER camp: camp invites/signings ran
        # after the generation compliance pass and could land a club
        # over the cap (21-man roster, -$125K) before opening night.
        try:
            from database_generator import DatabaseGenerator as _DG
            _DG._enforce_nhl_cap_compliance(
                getattr(self.league, 'teams', []) or [])
        except Exception as _cce:
            print(f"⚠️ Post-camp cap compliance skipped: {_cce}")
        print("Game setup complete with comprehensive player database.")
        print(f"Total players in database: {len(self.database_manager.all_players)}")
        print(f"Free agents available: {len(self.database_manager.get_free_agents())}")
        print(f"International players: {len(self.database_manager.international_players)}")
        print(f"Draft eligible players: {len(self.database_manager.draft_eligibles)}")
        # Rivalry lifecycle: seed the regional feuds for a brand-new
        # league. Guarded: existing saves keep their lived-in state.
        try:
            self._seed_regional_rivalries()
        except Exception as e:
            print(f"Regional rivalry seeding skipped: {e}")

        # Dress every club at season start, not just the user club:
        # AI teams with empty lineups get Auto Best, existing lineups
        # get the coach-upgrade scrub (GM lines stay law).
        try:
            from roster_limits import ensure_all_teams_lines
            ensure_all_teams_lines(
                [t for t in self.league.teams
                 if getattr(t, "league_name", "") == "National Hockey League"])
        except Exception as e:
            print(f"League lines populate skipped: {e}")

    def _generate_players(self, count):
        """
        Generates a pool of hockey players with realistic attributes and contracts.
        Ensures proper distribution of positions and realistic salaries based on skill level.
        Uses the position-specific attribute system when available.
        """
        players = []
        
        # Determine position distribution: goalies are ~10%, defensemen ~30%, forwards ~60%
        goalie_count = int(count * 0.1)
        defense_count = int(count * 0.3)
        forward_count = count - goalie_count - defense_count
        
        # Generate players by position
        # 1. Goalies
        for _ in range(goalie_count):
            age = max(18, min(40, int(random.gauss(27, 4))))  # Goalies peak a bit later
            
            if POSITION_SPECIFIC_ATTRIBUTES_AVAILABLE:
                # Use the new position-specific player system
                goalie = PlayerV2(
                    first_name=random.choice(FIRST_NAMES),
                    last_name=random.choice(LAST_NAMES),
                    age=age,
                    primary_position=PlayerPosition.GOALIE
                )
                # Set the highest attributes for goalies
                # (The system automatically handles other attributes)
                setattr(goalie, "reflexes", random.randint(50, 90))
                setattr(goalie, "positioning", random.randint(50, 90))
                setattr(goalie, "rebound_control", random.randint(50, 90))
            else:
                # Position-specific base attributes (legacy system)
                goalie_attrs = {
                    "goaltending": random.randint(50, 90),
                    "reflexes": random.randint(50, 100),
                    "positioning": random.randint(50, 100),
                    "rebound_control": random.randint(40, 100),
                    "puck_handling": random.randint(25, 90),
                    "glove_hand": random.randint(40, 90),
                    "stick_side": random.randint(40, 90),
                    "breakaway_skill": random.randint(40, 90),
                }
                
                # Generate common attributes
                common_attrs = self._generate_common_attributes(age)
                
                # Create goalie using the legacy system
                kwargs = {
                    "first_name": random.choice(FIRST_NAMES),
                    "last_name": random.choice(LAST_NAMES),
                    "age": age,
                    "primary_position": PlayerPosition.GOALIE,
                    **common_attrs,
                    **goalie_attrs
                }
                goalie = Player(**kwargs)
            
            # Generate appropriate contract
            self._generate_contract(goalie)
            players.append(goalie)
        
        # 2. Defensemen
        defense_positions = [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE, PlayerPosition.DEFENSE]
        for _ in range(defense_count):
            age = max(18, min(40, int(random.gauss(26, 5))))
            
            if POSITION_SPECIFIC_ATTRIBUTES_AVAILABLE:
                # Use the new position-specific player system
                # Map legacy positions to new system if needed
                if defense_positions[0] == PlayerPosition.LEFT_DEFENSE:
                    # Handle older enum format
                    position = PlayerPosition.DEFENSE
                else:
                    position = random.choice(defense_positions)
                    
                defenseman = PlayerV2(
                    first_name=random.choice(FIRST_NAMES),
                    last_name=random.choice(LAST_NAMES),
                    age=age,
                    primary_position=position
                )
                # Set the highest attributes for defensemen
                setattr(defenseman, "checking", random.randint(50, 90))
                setattr(defenseman, "defensive_awareness", random.randint(50, 90))
                setattr(defenseman, "shot_blocking", random.randint(50, 90))
                setattr(defenseman, "strength", random.randint(50, 90))
            else:
                # Position-specific base attributes (legacy system)
                defense_attrs = {
                    "checking": random.randint(50, 90),
                    "defensive_awareness": random.randint(50, 90),
                    "shot_blocking": random.randint(50, 90),
                    "stickhandling": random.randint(40, 90),
                    "passing": random.randint(40, 90),
                    "skating": random.randint(50, 90),
                    "strength": random.randint(50, 90),
                }
                
                # Common attributes
                common_attrs = self._generate_common_attributes(age)
                
                # Create defenseman using legacy system
                kwargs = {
                    "first_name": random.choice(FIRST_NAMES),
                    "last_name": random.choice(LAST_NAMES),
                    "age": age,
                    "primary_position": random.choice(defense_positions),
                    **common_attrs,
                    **defense_attrs
                }
                defenseman = Player(**kwargs)
            
            # Generate appropriate contract
            self._generate_contract(defenseman)
            players.append(defenseman)
        
        # 3. Forwards
        forward_positions = [PlayerPosition.CENTER, PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]
        for _ in range(forward_count):
            age = max(18, min(40, int(random.gauss(25, 5))))
            
            # Select position
            position = random.choice(forward_positions)
            
            if POSITION_SPECIFIC_ATTRIBUTES_AVAILABLE:
                # Use the new position-specific player system
                forward = PlayerV2(
                    first_name=random.choice(FIRST_NAMES),
                    last_name=random.choice(LAST_NAMES),
                    age=age,
                    primary_position=position
                )
                # Set the highest attributes for forwards
                setattr(forward, "shooting", random.randint(50, 90))
                setattr(forward, "passing", random.randint(50, 90))
                setattr(forward, "offensive_awareness", random.randint(50, 90))
                setattr(forward, "stickhandling", random.randint(50, 90))
                
                # Enhance centers with better faceoff skills
                if position == PlayerPosition.CENTER:
                    setattr(forward, "faceoffs", random.randint(50, 90))
            else:
                # Position-specific base attributes (legacy system)
                forward_attrs = {
                    "shooting": random.randint(40, 90),
                    "passing": random.randint(40, 90),
                    "offensive_awareness": random.randint(50, 90),
                    "deking": random.randint(40, 90),
                    "stickhandling": random.randint(40, 90),
                    "skating": random.randint(50, 90),
                }
                
                # Enhance centers with better faceoff skills
                if position == PlayerPosition.CENTER:
                    forward_attrs["faceoffs"] = random.randint(50, 90)
                
                # Common attributes
                common_attrs = self._generate_common_attributes(age)
                
                # Create forward using legacy system
                kwargs = {
                    "first_name": random.choice(FIRST_NAMES),
                    "last_name": random.choice(LAST_NAMES),
                    "age": age,
                    "primary_position": position,
                    **common_attrs,
                    **forward_attrs
                }
                forward = Player(**kwargs)
            
            # Generate appropriate contract
            self._generate_contract(forward)
            players.append(forward)
        
        return players
    
    def _generate_common_attributes(self, age):
        """Generate common attributes for all players with age-appropriate values."""
        # Young players have more development potential
        youth_bonus = max(0, 23 - age) * 0.1
        # Veterans have experience but declining physical traits
        veteran_penalty = max(0, age - 30) * 0.05
        
        return {
            # Mental attributes
            "determination": random.randint(25, 100),
            "teamwork": random.randint(25, 100),
            "leadership": random.randint(25, 100),
            "discipline": random.randint(25, 100),
            "flair": random.randint(25, 100),
            "consistency": random.randint(25, 100),
            "important_matches": random.randint(25, 100),
            "morale": 10,
            
            # Physical attributes (affected by age)
            "strength": min(100, max(25, int(random.randint(40, 90) * (1 + youth_bonus - veteran_penalty)))),
            "injury_proneness": min(100, max(5, int(random.randint(5, 75) * (1 - youth_bonus + veteran_penalty)))),
            "endurance": min(100, max(25, int(random.randint(40, 90) * (1 + youth_bonus - veteran_penalty)))),
            "stamina": min(100, max(25, int(random.randint(40, 90) * (1 + youth_bonus - veteran_penalty)))),
            "speed": min(100, max(25, int(random.randint(40, 90) * (1 + youth_bonus - veteran_penalty)))),
            "durability": min(100, max(25, int(random.randint(40, 90) * (1 - youth_bonus + veteran_penalty)))),
            
            # Advanced attributes
            "vision": random.randint(25, 100),
            "shooting_accuracy": random.randint(25, 100),
            "shooting_power": random.randint(25, 100),
            "passing_accuracy": random.randint(25, 100),
            "passing_creativity": random.randint(25, 100),
            "puck_protection": random.randint(25, 100),
            "deflections": random.randint(25, 100),
            "hockey_iq": random.randint(25, 100),
            "composure": random.randint(25, 100),
            "aggressiveness": random.randint(25, 100),
            "work_rate": random.randint(25, 100),
            "anticipation": random.randint(25, 100),
            "decision_making": random.randint(25, 100),
            "focus": random.randint(25, 100),
            "confidence": random.randint(25, 100),
            "acceleration": random.randint(25, 100),
            "balance": random.randint(25, 100),
            "agility": random.randint(25, 100),
            
            # Tendencies
            "shoot_pass_tendency": random.randint(0, 100),
            "hitting_tendency": random.randint(0, 100),
            
            # Potential
            "potential_grade": random.choice(['A', 'B', 'C', 'D', 'F']),
        }
    
    def _generate_contract(self, player):
        """Generate realistic contract details based on player age, skill, and position."""
        ovr = player.overall_rating()
        age = player.age
        position = player.primary_position
        
        # Base salary calculation
        if ovr >= 50:  # Star player
            base_salary = random.randint(8_000_000, 12_000_000)
        elif ovr >= 47:  # First line player
            base_salary = random.randint(5_000_000, 8_000_000)
        elif ovr >= 44:  # Second line player
            base_salary = random.randint(3_000_000, 5_000_000)
        elif ovr >= 40:  # Third line player
            base_salary = random.randint(1_500_000, 3_000_000)
        else:  # Fourth line or depth player
            base_salary = random.randint(750_000, 1_500_000)
        
        # Position adjustment
        if position == PlayerPosition.GOALIE:
            if ovr >= 50:  # Elite goalies command premium
                base_salary *= 1.2
            elif ovr < 44:  # Backup goalies get less
                base_salary *= 0.8
        elif position == PlayerPosition.CENTER:
            base_salary *= 1.1  # Centers slightly more valuable
        
        # Age adjustment
        if age < 25:  # Entry-level and bridge deals
            base_salary *= 0.8
            max_years = 3
        elif 25 <= age <= 30:  # Prime years, longer deals
            max_years = 8
        else:  # Veterans, shorter deals
            base_salary *= (1.0 - min(0.3, (age - 30) * 0.05))  # 5% reduction per year over 30, max 30%
            max_years = max(1, 8 - (age - 30))
        
        # Contract length
        if ovr >= 50:
            years = random.randint(max(1, max_years - 2), max_years)
        elif ovr >= 44:
            years = random.randint(max(1, max_years - 4), max_years - 1)
        else:
            years = random.randint(1, min(3, max_years))
        
        # Ensure minimum salary
        salary = max(750_000, int(base_salary))
        
        # Apply contract details
        player.contract.salary = salary
        player.contract.years_remaining = years
        
        # Trade protection: the same demand model the user negotiates
        # against (trade_engine.clause_demand_score) -- stars with leverage
        # get clauses, kids don't, no flat dice roll.
        import trade_engine as _te
        _demand = _te.clause_demand_score(player)
        if random.random() < _demand * 0.85:
            if ovr >= 86 and random.random() < 0.35:
                player.contract.no_movement_clause = True
            else:
                player.contract.no_trade_clause = True
                if random.random() < 0.55:
                    player.contract.modified_ntc_teams = random.choice(
                        [8, 10, 12, 15, 16, 20])

    def _generate_staff(self, count):
        """Generate staff with strategic role distribution for EHM-style management"""
        staff_list = []
        
        # Calculate how many of each core role we need (at least 1 per team for essential roles)
        teams_count = 32
        
        # Define role priorities and restrictions
        unique_roles = [
            StaffRole.GENERAL_MANAGER,
            StaffRole.HEAD_COACH
        ]
        
        essential_roles = [
            StaffRole.GENERAL_MANAGER,
            StaffRole.HEAD_COACH,
            StaffRole.ASSISTANT_COACH, 
            StaffRole.GOALIE_COACH,
            StaffRole.ASSISTANT_GENERAL_MANAGER,
            StaffRole.HEAD_SCOUT
        ]
        
        common_roles = [
            StaffRole.ASSISTANT_COACH,
            StaffRole.ASSOCIATE_COACH,
            StaffRole.SKILLS_COACH,
            StaffRole.CONDITIONING_COACH,
            StaffRole.STRENGTH_COACH,
            StaffRole.PROFESSIONAL_SCOUT,
            StaffRole.AMATEUR_SCOUT,
            StaffRole.TEAM_DOCTOR,
            StaffRole.PHYSIOTHERAPIST,
            StaffRole.EQUIPMENT_MANAGER,
            StaffRole.SKATING_COACH,
            StaffRole.VIDEO_COACH,
            StaffRole.ANALYTICS_DIRECTOR,
        ]
        
        # Create exact number needed for unique roles (one per team + extras)
        for role in unique_roles:
            for _ in range(teams_count + 3):  # Small buffer for unique roles
                staff_list.append(Staff(random.choice(FIRST_NAMES), random.choice(LAST_NAMES), role))
        
        # Create sufficient essential roles (at least 2 per team for flexibility)
        for role in essential_roles:
            if role not in unique_roles:  # Don't double-count unique roles
                for _ in range(teams_count * 2 + 5):  # More buffer for essential roles
                    staff_list.append(Staff(random.choice(FIRST_NAMES), random.choice(LAST_NAMES), role))
        
        # Fill remaining with common roles
        remaining_count = count - len(staff_list)
        for _ in range(remaining_count):
            role = random.choice(common_roles)
            staff_list.append(Staff(random.choice(FIRST_NAMES), random.choice(LAST_NAMES), role))
        
        return staff_list

    def _distribute_staff(self, staff):
        """
        Distributes staff to teams ensuring each team has essential EHM-style staff with proper role distribution.
        """
        # Shuffle staff to randomize distribution
        random.shuffle(staff)
        
        # Process each team
        for team in self.league.teams:
            # Add staff - Ensure each team has essential EHM-style staff with proper role distribution
            team.staff = []  # Reset staff list to ensure clean assignment
            
            # Define role assignment priorities and restrictions
            unique_roles = [StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH]
            essential_roles = [
                StaffRole.GENERAL_MANAGER,
                StaffRole.HEAD_COACH,
                StaffRole.ASSISTANT_COACH,
                StaffRole.GOALIE_COACH,
                StaffRole.ASSISTANT_GENERAL_MANAGER,
                StaffRole.HEAD_SCOUT
            ]
            
            # Additional roles that can be assigned (allowing multiples)
            additional_roles = [
                StaffRole.ASSOCIATE_COACH,
                StaffRole.POWER_PLAY_COACH,
                StaffRole.PENALTY_KILL_COACH,
                StaffRole.SKILLS_COACH,
                StaffRole.CONDITIONING_COACH,
                StaffRole.SKATING_COACH,
                StaffRole.PROFESSIONAL_SCOUT,
                StaffRole.AMATEUR_SCOUT,
                StaffRole.EUROPEAN_SCOUT,
                StaffRole.ADVANCE_SCOUT,
                StaffRole.VIDEO_COACH,
                StaffRole.EQUIPMENT_MANAGER,
                StaffRole.TEAM_DOCTOR,
                StaffRole.PHYSIOTHERAPIST,
                StaffRole.STRENGTH_COACH,
                StaffRole.STATISTICIAN,
                StaffRole.MEDIA_RELATIONS
            ]
            
            assigned_unique_roles = set()
            staff_count = 0
            max_staff_per_team = 25  # Realistic staff size for hockey organization
            
            # First, assign essential roles (one per team for unique roles)
            for role in essential_roles:
                if staff_count >= max_staff_per_team:
                    break
                    
                # Find staff member for this role
                for staff_member in staff:
                    if (staff_member.role == role and 
                        staff_member not in [s for team_check in self.league.teams for s in team_check.staff] and
                        (role not in unique_roles or role not in assigned_unique_roles)):
                        
                        team.staff.append(staff_member)
                        staff_count += 1
                        
                        if role in unique_roles:
                            assigned_unique_roles.add(role)
                        break
            
            # Then assign additional staff up to the team limit
            available_staff = [s for s in staff if s not in [staff_check for team_check in self.league.teams for staff_check in team_check.staff]]
            random.shuffle(available_staff)
            
            for staff_member in available_staff:
                if staff_count >= max_staff_per_team:
                    break
                    
                # Skip if it's a unique role that's already assigned
                if (staff_member.role in unique_roles and 
                    staff_member.role in assigned_unique_roles):
                    continue
                
                team.staff.append(staff_member)
                staff_count += 1
                
                if staff_member.role in unique_roles:
                    assigned_unique_roles.add(staff_member.role)
        
        # Create free agent staff pool from remaining unassigned staff
        assigned_staff = [staff_member for team in self.league.teams for staff_member in team.staff]
        unassigned_staff = [s for s in staff if s not in assigned_staff]
        
        # Add remaining staff to free agent pool
        self.league.free_agent_staff = unassigned_staff
        
        print(f"Staff distribution complete. Each team has an average of {sum(len(team.staff) for team in self.league.teams) / len(self.league.teams):.1f} staff members.")
        print(f"Free agent staff available: {len(self.league.free_agent_staff)}")
    
    @property
    def free_agents(self):
        """Canonical free-agent pool: league.free_agents (same list object,
        so append/remove by callers actually moves the pool).

        S1 softlock (soak seeds 101/202/404, July 1 salary floor): the old
        body returned database_manager.get_free_agents() whenever the
        attribute existed -- but database_manager is None after load_game
        (only setup_new_game sets it), so every loaded career crashed here
        with AttributeError. The floor blocker's headless auto_action
        swallowed it into a news line and the calendar parked forever.
        It also returned a derived copy in fresh careers, so appends to
        gm.free_agents silently vanished."""
        league = getattr(self, 'league', None)
        if league is not None:
            pool = getattr(league, 'free_agents', None)
            if pool is None:
                pool = league.free_agents = []
            return pool
        dbm = getattr(self, 'database_manager', None)
        if dbm is not None:
            return dbm.get_free_agents()
        return []

    @free_agents.setter
    def free_agents(self, pool):
        # save_load_system assigns gm.free_agents on restore; without a
        # setter that raised AttributeError and was swallowed, leaving a
        # stale mirror. Route it to the canonical holders.
        league = getattr(self, 'league', None)
        if league is not None:
            league.free_agents = pool
        dbm = getattr(self, 'database_manager', None)
        if dbm is not None:
            dbm.free_agents = pool

    def get_all_players(self):
        """Get all players from the database manager."""
        dbm = getattr(self, 'database_manager', None)
        if dbm is not None and getattr(dbm, 'all_players', None):
            return list(dbm.all_players.values())
        else:
            # Fallback: collect from teams and free agents
            all_players = list(self.league.free_agents)
            for team in self.league.teams:
                all_players.extend(team.roster)
                all_players.extend(team.ahl_roster)  # Fixed: use ahl_roster instead of ahl
                all_players.extend(team.prospects)
            return all_players

    def _validate_staff_assignments(self, team):
        """Validate that a team has proper staff assignments with no duplicate unique roles"""
        unique_roles = [StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH]
        role_count = {}
        
        # Count occurrences of each role
        for staff_member in team.staff:
            role = staff_member.role
            role_count[role] = role_count.get(role, 0) + 1
        
        # Check for violations of unique role constraints
        violations = []
        for role in unique_roles:
            count = role_count.get(role, 0)
            if count == 0:
                violations.append(f"Missing {role.value}")
            elif count > 1:
                violations.append(f"Multiple {role.value}s ({count})")
        
        if violations:
            print(f"WARNING - {team.team_name} staff violations: {', '.join(violations)}")
            # Fix violations by reassigning duplicate unique roles
            self._fix_staff_violations(team, role_count)
    
    def _fix_staff_violations(self, team, role_count):
        """Fix staff role violations by reassigning duplicate unique roles"""
        unique_roles = [StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH]
        fallback_roles = [
            StaffRole.ASSISTANT_COACH,
            StaffRole.ASSOCIATE_COACH,
            StaffRole.SKILLS_COACH,
            StaffRole.PROFESSIONAL_SCOUT,
            StaffRole.CONDITIONING_COACH
        ]
        
        for role in unique_roles:
            count = role_count.get(role, 0)
            if count > 1:
                # Find all staff with this role
                duplicate_staff = [s for s in team.staff if s.role == role]
                # Keep the first one, reassign the others
                for i in range(1, len(duplicate_staff)):
                    staff_to_reassign = duplicate_staff[i]
                    new_role = random.choice(fallback_roles)
                    print(f"  Reassigning {staff_to_reassign.full_name} from {role.value} to {new_role.value}")
                    staff_to_reassign.role = new_role
    
    def _get_staff_breakdown(self, staff_list):
        """Get a breakdown of staff roles for reporting"""
        role_count = {}
        for staff_member in staff_list:
            role = staff_member.role
            role_count[role] = role_count.get(role, 0) + 1
        
        # Create readable breakdown
        breakdown_parts = []
        important_roles = [
            StaffRole.GENERAL_MANAGER,
            StaffRole.HEAD_COACH,
            StaffRole.ASSISTANT_COACH,
            StaffRole.GOALIE_COACH
        ]
        
        for role in important_roles:
            count = role_count.get(role, 0)
            if count > 0:
                role_name = role.value
                if count > 1:
                    breakdown_parts.append(f"{count} {role_name}s")
                else:
                    breakdown_parts.append(f"1 {role_name}")
        
        # Add count of other roles
        other_count = sum(role_count.get(role, 0) for role in role_count if role not in important_roles)
        if other_count > 0:
            breakdown_parts.append(f"{other_count} others")
        
        return ", ".join(breakdown_parts)

    def sign_free_agent_staff(self, staff, salary, years, assignment="nhl"):
        """Hire a free-agent staffer onto the user's team.

        (Previously missing -- the staff contract dialog called this and
        crashed. Now implemented.) Firing/hiring an Analytics Director
        refreshes the club's analytics department quality via
        refresh_analytics_quality(); hiring a pro scout gives the user a
        new eye with a blank track record to build.

        assignment: "nhl" (default) or "ahl" -- which club the staffer
        joins. Lets the user hire an AHL GM / AHL coach directly.
        """
        try:
            team = getattr(self, "user_team", None)
            league = getattr(self, "league", None)
            if team is None or staff is None:
                return False
            assignment = (str(assignment or "nhl").lower()
                          if str(assignment or "").lower() in ("nhl", "ahl")
                          else "nhl")
            self._last_staff_hire_error = ""
            # League-wide staff budget + board-consequence gate
            # (lane4). Was: budget check inside try/except-pass, so a
            # broken check hired anyway, and a frozen board still
            # approved any staff salary. Now fail-closed with the
            # reason on _last_staff_hire_error for the UI to surface.
            # Board terms mirror the player signing gate: frozen
            # approves only essential hires (<= $150k); confidence
            # <40 cuts the approved staff budget to 75%; 40-69
            # approval is refused above 30% of the staff budget.
            try:
                _salary = int(salary)
                _budget = int(getattr(team, "staff_budget", 0) or 0)
                # Item 9: payroll incl. severance dead money.
                _payroll = int(team.staff_payroll())
                _board = getattr(getattr(self, "career", None),
                                 "board", None)
                _terms = _board.consequence_terms() if _board else None
                _mult = float((_terms or {}).get(
                    "spending_multiplier", 1.0))
                if _terms and _terms.get("frozen") and _salary > 150_000:
                    self._last_staff_hire_error = (
                        "The board has frozen spending: no staff hire "
                        "above $150,000 will be approved.")
                    return False
                if _payroll + _salary > max(
                        int(_budget * _mult), _payroll + 150_000):
                    self._last_staff_hire_error = (
                        "Over the board-approved staff budget "
                        f"(${int(_budget * _mult):,} of "
                        f"${_budget:,} at {_mult:.0%} approval).")
                    return False
                if (_terms and _terms.get("approval_required")
                        and _mult >= 1.0 and _budget > 0
                        and _salary > 0.30 * _budget):
                    self._last_staff_hire_error = (
                        "Board approval required and refused for a "
                        "staff salary over 30% of the staff budget.")
                    return False
            except Exception as _hire_gate_e:
                self._last_staff_hire_error = (
                    f"Could not verify staff budget/board approval: "
                    f"{_hire_gate_e}")
                return False
            # Item 9: the hire itself goes through the staff-market
            # gate -- approach rules (a rival's contracted staffer is
            # not a free agent), unique chairs, budget bind, source
            # removal + successor promotion on a poach. Acceptance was
            # already rolled by the calling view.
            import staff_market as _sm_hire
            _ok, _msg = _sm_hire.hire_staff(
                league, team, staff, int(salary), int(years),
                assignment=assignment,
                current_date=getattr(self, "current_date", None),
                force_accept=True)
            if not _ok:
                self._last_staff_hire_error = _msg
                return False
            try:
                import analytics_scouting as _as
                _as.refresh_analytics_quality(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Pre-season coach expectations meeting: a new head coach means
            # a new meeting. The hire lands on the user's team here, so arm
            # the user club (guarded; never breaks the signing).
            try:
                from game_classes import StaffRole as _SR
                if (getattr(staff, "role", None) == _SR.HEAD_COACH
                        and str(assignment).lower() == "nhl"):
                    from coach_season_meeting import on_coach_hired
                    on_coach_hired(team, game_manager=self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # D41 Phase 1: a new head scout means new eyes on the FA pool --
            # re-tier through the new scout's judgment.
            try:
                from game_classes import StaffRole as _SR2
                from scout_tiering import retier_on_scout_change as _retier
                if getattr(staff, "role", None) == _SR2.HEAD_SCOUT:
                    _retier(team, league)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return True
        except Exception as _hire_e:
            self._last_staff_hire_error = f"Staff hire failed: {_hire_e}"
            return False

    def release_staff(self, staff):
        """Release a staffer from the user's team back to the free-agent pool.

        P15: firing is no longer free -- the club owes severance (dead
        money against the staff budget) and the room's trust in the GM
        takes a hit. See game_classes.process_staff_severance.
        """
        try:
            team = getattr(self, "user_team", None)
            league = getattr(self, "league", None)
            if team is None or staff is None:
                return False
            if staff in list(getattr(team, "staff", []) or []):
                try:
                    from game_classes import process_staff_severance
                    _sev = process_staff_severance(team, staff)
                except Exception:
                    _sev = {}
                team.staff.remove(staff)
                try:
                    _sname = (f"{getattr(staff, 'first_name', '')} "
                              f"{getattr(staff, 'last_name', '')}").strip()
                    if _sev and hasattr(self, "news_log"):
                        self.news_log.append({
                            "date": self.current_date,
                            "story": (f"📋 {_sname or 'Staffer'} released -- "
                                      f"${_sev.get('amount', 0):,} in "
                                      f"severance counts against the staff "
                                      f"budget."),
                        })
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            pool = getattr(league, "free_agent_staff", None)
            if pool is not None and staff not in pool:
                pool.append(staff)
            try:
                import analytics_scouting as _as
                _as.refresh_analytics_quality(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return True
        except Exception:
            return False

    def _assign_captaincy(self, team):
        """Assigns captain and alternate captains based on leadership attributes."""
        if not team.roster:
            return
            
        # Sort players by leadership
        leaders = sorted(team.roster, key=lambda p: p.leadership, reverse=True)
        
        # Assign captain (highest leadership)
        if leaders:
            leaders[0].captaincy = 'C'
            
        # Assign alternates (next two highest)
        if len(leaders) > 1:
            leaders[1].captaincy = 'A'
        if len(leaders) > 2:
            leaders[2].captaincy = 'A'
    
    def get_captaincy_deadline_info(self):
        """Days until opening night (first regular-season game) and deadline date.

        Used for the visible preseason captaincy timeline. Returns
        (days_remaining, deadline_date) or (None, None) if the schedule
        isn't available. Display-free, headless-safe.
        """
        try:
            from datetime import date as _date
            today = getattr(self, "current_date", None)
            if today is None:
                return None, None
            sched = getattr(getattr(self, "league", None), "schedule", None)
            if not sched:
                return None, None
            # Find the earliest non-preseason game on/after today.
            best = None
            for g in sched:
                try:
                    if isinstance(g, dict):
                        gd = g.get("date")
                        is_pre = bool(g.get("preseason"))
                    else:
                        gd = g[0] if len(g) > 0 else None
                        is_pre = False
                        # tuple schedules don't flag preseason; infer by
                        # month: September games are preseason.
                        try:
                            if getattr(gd, "month", 10) == 9:
                                is_pre = True
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    if is_pre or gd is None or gd < today:
                        continue
                    if best is None or gd < best:
                        best = gd
                except Exception:
                    continue
            if best is None:
                return None, None
            days = (best - today).days
            return max(0, days), best
        except Exception:
            return None, None

    def _ensure_captaincy(self, team) -> "str | None":
        """NHL Rule 6.1: every club must have exactly one captain -- and it
        can't be a goaltender. Idempotent: a valid existing captain is
        never overwritten, alternates are only topped up to two. Returns
        the new captain's name when one had to be named, else None."""
        try:
            from game_classes import PlayerPosition as _PP
        except Exception:
            _PP = None
        roster = list(getattr(team, "roster", None) or [])
        if not roster:
            return None

        def _is_goalie(p):
            from position_utils import is_goalie as _shared_is_goalie
            return _shared_is_goalie(p)

        def _lead(p):
            try:
                return int(getattr(p, "leadership", 50) or 50)
            except Exception:
                return 50

        def _tenure(p):
            try:
                return int(getattr(p, "team_tenure_years", 0) or 0)
            except Exception:
                return 0

        # Strip invalid letters first: goalie captains, duplicate Cs.
        changed = False
        for p in roster:
            if getattr(p, "captaincy", "") == "C" and _is_goalie(p):
                try:
                    p.captaincy = ""
                    changed = True
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        captains = [p for p in roster if getattr(p, "captaincy", "") == "C"]
        new_captain = None
        if len(captains) != 1:
            for p in captains:
                try:
                    p.captaincy = ""
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            skaters = [p for p in roster if not _is_goalie(p)]
            pool = skaters or roster

            def _ovr(p):
                try:
                    return int(p.overall_rating())
                except Exception:
                    return 0

            pick = max(pool, key=lambda p: (_lead(p), _tenure(p), _ovr(p)))
            try:
                pick.captaincy = "C"
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            new_captain = getattr(pick, "full_name", "A new captain")
            changed = True
        # Top up alternates to two among non-captain skaters.
        try:
            alternates = [p for p in roster
                          if getattr(p, "captaincy", "") == "A"]
            if len(alternates) < 2:
                cands = sorted(
                    (p for p in roster
                     if getattr(p, "captaincy", "") not in ("C", "A")
                     and not _is_goalie(p)),
                    key=lambda p: (_lead(p), _tenure(p)), reverse=True)
                for p in cands[:2 - len(alternates)]:
                    p.captaincy = "A"
                    changed = True
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if changed:
            # Item 7 follow-up: stamp letters dealt by auto-repair so the
            # human club can later be told apart from a human choice.
            try:
                team._captaincy_auto_assigned = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return new_captain

    # --- Item 7: mandatory captaincy user-choice blocker -------------------
    @staticmethod
    def _cap_letter_is_goalie(p) -> bool:
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(p)

    def _captaincy_needs_choice(self, team) -> bool:
        """True when the club does not already wear exactly 1 C + 2 As.

        Goalie-held letters count as invalid (NHL Rule 6.1). Display-free,
        so headless QA can exercise the firing logic without a display.
        """
        roster = list(getattr(team, "roster", None) or [])
        if not roster:
            return False
        caps = [p for p in roster if getattr(p, "captaincy", "") == "C"]
        alts = [p for p in roster if getattr(p, "captaincy", "") == "A"]
        if len(caps) != 1 or len(alts) != 2:
            return True
        if self._cap_letter_is_goalie(caps[0]):
            return True
        return any(self._cap_letter_is_goalie(p) for p in alts)

    def _captaincy_mandatory_window_open(self, team) -> bool:
        """True only while the mandatory captains picker may still fire
        for this club: before its first REGULAR-SEASON game of the
        season. R1(a): the dialog must never interrupt a season in
        progress -- past opening night, missing letters are repaired
        quietly via _ensure_captaincy instead.

        Signal: league.standings is rebuilt to 0-0-0 at season init and
        preseason exhibitions never touch it, so W+L+OTL > 0 means this
        club has started its regular season. Display-free, headless-QA
        safe. Fail-open (True) when the standings are unavailable so a
        weird state can never silently skip the pre-season prompt.
        """
        try:
            standings = getattr(getattr(self, "league", None),
                                "standings", None) or {}
            st = standings.get(getattr(team, "team_name", ""), None) or {}
            gp = (int(st.get("W", 0) or 0) + int(st.get("L", 0) or 0)
                  + int(st.get("OTL", 0) or 0))
            return gp == 0
        except Exception:
            return True

    def _validate_captaincy_pick(self, team, captain_name,
                                 alt1_name, alt2_name):
        """Validate a 1C+2A pick. Returns an error string when the pick is
        illegal, None when it is legal. Display-free, headless-QA safe."""
        by_name = {}
        for p in (getattr(team, "roster", None) or []):
            by_name.setdefault(getattr(p, "full_name", ""), p)
        c = (captain_name or "").strip()
        a1 = (alt1_name or "").strip()
        a2 = (alt2_name or "").strip()
        if not c or c not in by_name:
            return "Choose a captain (C) to continue."
        if not a1 or a1 not in by_name or not a2 or a2 not in by_name:
            return "Choose two alternate captains (A) to continue."
        if c == a1 or c == a2:
            return ("One player cannot wear both the C and an A \u2014 "
                    "pick a different alternate.")
        if a1 == a2:
            return "Pick two different alternate captains."
        if self._cap_letter_is_goalie(by_name[c]):
            return ("NHL Rule 6.1: a goaltender cannot be captain \u2014 "
                    "choose a skater for the C.")
        if (self._cap_letter_is_goalie(by_name[a1])
                or self._cap_letter_is_goalie(by_name[a2])):
            return ("NHL Rule 6.1: a goaltender cannot wear a letter \u2014 "
                    "choose skaters for the As.")
        # Voluntary-swap cooldown (captaincy_change.apply_letter_change
        # enforces it again on write; surface it here so the picker
        # shows the reason instead of a generic save failure).
        try:
            import captaincy_change as _cc
            err = _cc.letter_change_error(
                team, by_name[c], [by_name[a1], by_name[a2]],
                getattr(self, "current_date", None),
                season_started=self._captaincy_season_started(team))
            if err:
                return err
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return None

    def _captaincy_season_started(self, team) -> bool:
        """True once this club has played a regular-season game.

        Standings are rebuilt 0-0-0 at season init and preseason never
        touches them (same signal as the mandatory-window check);
        team.games_played is the fallback. Display-free.
        """
        try:
            if int(getattr(team, "games_played", 0) or 0) > 0:
                return True
            standings = getattr(getattr(self, "league", None),
                                "standings", None) or {}
            st = standings.get(getattr(team, "team_name", ""), None) or {}
            gp = (int(st.get("W", 0) or 0) + int(st.get("L", 0) or 0)
                  + int(st.get("OTL", 0) or 0))
            return gp > 0
        except Exception:
            return False

    def _persist_captaincy_pick(self, team, captain_name,
                                alt1_name, alt2_name):
        """Write a validated 1C+2A pick onto the roster's captaincy field,
        the same by-name way the manual Set Captains tool does.

        Goes through captaincy_change.apply_letter_change: a voluntary
        mid-season swap is no longer free -- deposing a captain takes
        the deposition fallout, losing a letter loses its tenure, and
        the next voluntary change is cooldown-blocked (ValueError,
        letters untouched). Preseason picks stay free.
        """
        c = (captain_name or "").strip()
        a1 = (alt1_name or "").strip()
        a2 = (alt2_name or "").strip()
        by_name = {}
        for p in (getattr(team, "roster", None) or []):
            by_name.setdefault(getattr(p, "full_name", ""), p)
        import captaincy_change as _cc
        report = _cc.apply_letter_change(
            team, by_name.get(c),
            [by_name[n] for n in (a1, a2) if n in by_name],
            today=getattr(self, "current_date", None),
            league=getattr(self, "league", None),
            season_started=self._captaincy_season_started(team))
        for line in (report.get("news") or []):
            try:
                self.news_log.append(
                    {"date": getattr(self, "current_date", None),
                     "story": line})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # A human just chose these letters: never mistake them for
        # auto-repair later.
        try:
            team._captaincy_auto_assigned = False
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return report

    def _opening_night_captaincy_check(self, team, user_team):
        """One club's captaincy step. Returns the new captain's name when
        auto-repair named one (for the news story), else None.

        Phase-aware: during preseason the human club gets a non-blocking
        reminder (inbox task) instead of the modal picker -- captains are
        required before opening night, not before preseason. At the
        regular-season phase the mandatory picker blocks until the user
        chooses. AI clubs always take the silent auto-repair path.
        """
        if team is user_team and self._captaincy_needs_choice(team):
            phase = getattr(self, "_captaincy_check_phase", "regular")
            if phase == "preseason":
                # Non-blocking: remind the user to name captains before
                # opening night. The regular-season phase will enforce it.
                try:
                    self._captaincy_choice_pending = True
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return None
            self._require_captaincy_choice(team)
            return None
        return self._ensure_captaincy(team)

    def _require_captaincy_choice(self, team) -> bool:
        """Item 7: modal continuation blocker for the human club.

        Raises the non-dismissible captain picker and blocks until the
        user confirms exactly 1 C + 2 As. Returns True when a valid choice
        was made and persisted. When no display/popup manager is available
        (headless new-game setup), arms _captaincy_choice_pending instead
        so the GUI raises the blocker on startup -- never crashes.

        R1(a): the modal fires only before the club's first game of the
        season. Past that point the picker is never raised; missing
        letters are repaired quietly via _ensure_captaincy so the dialog
        can never interrupt a season in progress.
        """
        if not self._captaincy_needs_choice(team):
            self._captaincy_choice_pending = False
            return True
        if not self._captaincy_mandatory_window_open(team):
            try:
                self._ensure_captaincy(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            ok = not self._captaincy_needs_choice(team)
            self._captaincy_choice_pending = not ok
            return ok
        app = getattr(self, "app", None)
        mgr = getattr(app, "popup_manager", None) if app is not None else None
        if mgr is None:
            self._captaincy_choice_pending = True
            return False
        # R18: the Tk-only MandatoryCaptainsWindow lives in the legacy
        # windows module, which the native bundle must not import (tkinter
        # is hard-excluded). The legacy Tk app exposes
        # raise_mandatory_captains_window(); other hosts (native Qt,
        # headless) leave _captaincy_choice_pending armed and raise their
        # own blocker -- identical to the old ImportError fail-soft.
        raise_fn = getattr(app, "raise_mandatory_captains_window", None)
        if raise_fn is None:
            self._captaincy_choice_pending = True
            return False
        try:
            raise_fn(team)
        except Exception:
            self._captaincy_choice_pending = True
            return False
        ok = not self._captaincy_needs_choice(team)
        self._captaincy_choice_pending = not ok
        if ok:
            try:
                caps = [p for p in (getattr(team, "roster", None) or [])
                        if getattr(p, "captaincy", "") == "C"]
                if caps:
                    _story = (
                        f"\u00a9 {caps[0].full_name} has been named captain of "
                        f"the {getattr(team, 'team_name', 'club')}.")
                    # add_news lives on the GUI; the manager only holds it
                    # via .app.
                    _add = getattr(getattr(self, "app", None),
                                   "add_news", None)
                    if callable(_add):
                        _add(_story)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return ok

    def _claim_user_team_captaincy(self, team) -> bool:
        """Reclaim the human club's letters from auto-repair.

        New-game setup auto-repairs every club before the user's team is
        known; without this, the user would silently inherit those letters
        and never be asked. When the club's letters came from auto-repair
        (stamped by _ensure_captaincy), strip them so the user picks during
        preseason. The picker is NOT armed here -- captaincy is required
        before opening night, not at setup. The phase check (first
        preseason + first regular-season game day) prompts the user.
        Returns True when letters were stripped.
        """
        if team is None:
            return False
        try:
            if getattr(team, "_captaincy_auto_assigned", False):
                for p in (getattr(team, "roster", None) or []):
                    try:
                        p.captaincy = None
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                try:
                    team._captaincy_auto_assigned = False
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Do NOT arm _captaincy_choice_pending -- no blocker at
                # setup. The preseason phase check will prompt the user.
                return True
            # If the club has no valid letters, leave it letter-less; the
            # preseason phase check will prompt. Never auto-repair the
            # human club, never block at setup.
            if self._captaincy_needs_choice(team):
                return True
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return False

    def _captaincy_blocker_suppressed(self) -> bool:
        """Display-free: True while the mandatory-captains Continue blocker
        must stay suppressed. That is the fantasy draft itself (its own
        blocker covers it) and the post-fantasy-draft deferral window:
        rosters are letter-less by design until the first preseason game
        day arms the picker. Headless-QA safe."""
        if getattr(self, 'pending_fantasy_draft', False):
            return True
        return bool(getattr(self, '_fantasy_draft_captaincy_deferred', False))

    def set_user_team(self, team_name):
        """Set the user's selected team"""
        # Find the team by name
        user_team = None
        for team in self.league.teams:
            if team.team_name == team_name:
                user_team = team
                break
        
        if user_team:
            self.user_team = user_team
            for _t in self.league.teams:
                _t.is_user_team = _t is user_team
            print(f"User team set to: {team_name}")
            # Item 7 follow-up: setup auto-repairs every club before the
            # user's team is known -- reclaim the human club so the user
            # picks its captains instead of inheriting auto-repair.
            self._claim_user_team_captaincy(user_team)
            # Pre-season coach expectations meeting (new save): the user
            # club arms its season meeting; every AI club resolves its
            # meeting immediately. Defers while a fantasy draft is pending
            # (the draft completion re-arms with real rosters). Guarded:
            # a meeting failure must never break new-game setup.
            try:
                from coach_season_meeting import on_new_save
                on_new_save(self, user_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Update team colors in UI if the UI is already set up
            if hasattr(self, 'modern_theme') and hasattr(self, 'style'):
                self._update_team_colors()
            # D41 Phase 1: tier the FA pool through the user's head scout's
            # eyes -- new eyes, new reads on who's NHL/AHL/Euro material.
            try:
                from scout_tiering import tier_free_agents as _tier_fa
                _tier_fa(self.league, user_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        else:
            print(f"Warning: Could not find team '{team_name}'. Available teams:")
            for team in self.league.teams:
                print(f"  - {team.team_name}")

    def _heal_injured_player(self, team, player, _inj):
        """Clear every injury flag on a recovered player. (Extracted so the
        BUG-026 zero-counter path and the normal countdown path share one
        heal sequence.) Never raises."""
        try:
            # Player is healed!
            player.is_injured = False
            player.injury_type = "None"
            player.games_remaining_injured = 0
            # B18 (fixed 2026-09-30): keep the legacy string consistent --
            # stale injury_status values from the old hit path must not
            # linger after recovery.
            try:
                player.injury_status = "Healthy"
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                player.in_concussion_protocol = False
                # Re-aggravation window opens on return.
                player.games_since_return = 0
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if _inj is not None:
                try:
                    _inj.clear_injury_flag(team, player)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            print(f"✅ {player.first_name} {player.last_name} has recovered from injury!")

            # Notify if it's the user's team
            if hasattr(self, 'user_team') and team == self.user_team:
                if hasattr(self, 'news_log'):
                    self.news_log.append({'date': self.current_date, 'story': f"🏥 {player.first_name} {player.last_name} has recovered from injury and is available."})
            # IR/LTIR return flow (ir_system.py, Muck 2026-10-02): a healed
            # player on IR/LTIR must be activated. IR needs the 7-day minimum;
            # LTIR needs cap room for the returning hit. Never raises.
            try:
                import ir_system as _irs
                _st = _irs.ir_status_of(player)
                if _st in ("IR", "LTIR"):
                    _is_user = (hasattr(self, 'user_team')
                                and team == self.user_team)
                    ok, reason = _irs.activate_player(
                        team, player, getattr(self, 'current_date', None))
                    if ok:
                        if hasattr(self, 'news_log'):
                            self.news_log.append({
                                'date': self.current_date,
                                'story': (
                                    f"📋 {player.first_name} {player.last_name} "
                                    f"activated from {_st}.")})
                    elif _is_user and hasattr(self, 'news_log'):
                        # Healed but blocked (IR minimum or LTIR cap room):
                        # surface it so the GM knows what to do.
                        self.news_log.append({
                            'date': self.current_date,
                            'story': (
                                f"📋 {player.first_name} {player.last_name} "
                                f"is healthy but cannot come off {_st} yet: "
                                f"{reason}")})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    @staticmethod
    def _played_team_names(teams_played):
        """Normalize a teams_played collection to a set of team names.

        Production day loops pass Team OBJECTS (schedule entries carry
        home_team/away_team objects); tests/harnesses pass names. The
        old membership check compared team.team_name against the raw
        collection, so object form never matched and injury recovery /
        suspension service never ticked in production (P0, 2026-12-24:
        dressed pool collapsed, GPG 2.047 / SV .931 / Art Ross 167 vs
        name-form 2.358 / .921 / 70.9). None passes through: it means
        "league off-day / no restriction" and every team ticks (the
        offseason healing path). An empty collection means nobody
        played and nothing ticks.
        """
        if teams_played is None:
            return None
        names = set()
        for entry in teams_played:
            if isinstance(entry, str):
                names.add(entry)
            else:
                name = getattr(entry, 'team_name', None)
                if name:
                    names.add(name)
        return names

    def _process_injury_recovery(self, teams_played=None):
        """Process injury recovery for all players.

        Decrements games_remaining_injured once per GAME PLAYED (not per day):
        only players whose team played today count down, and players hurt in
        today's game start counting down with their next missed game.

        W4 (icetime-ecosystem): no longer a pure countdown --
          * rehab setbacks (injury_data.roll_setback): injuries can get worse
            before they get better; medical-staff quality modifies the odds;
          * days_missed / career_games_missed increment on every tick (they
            were seeded at generation and never updated);
          * recovered players start a re-aggravation window
            (games_since_return) during which the general injury roll hits
            them harder -- the mechanic behind the physio report's
            "rushing him back risks re-injury" warning;
          * concussion-protocol flag clears on return.
        """
        teams_played = self._played_team_names(teams_played)
        try:
            import injury_data as _inj
        except Exception:
            _inj = None
        for team in self.league.teams:
            if teams_played is not None and team.team_name not in teams_played:
                continue
            for player in team.roster:
                if not getattr(player, 'is_injured', False):
                    # Re-aggravation clock ticks for healthy recently-returned
                    # players (one tick per team game, like recovery).
                    try:
                        gsr = getattr(player, 'games_since_return', None)
                        if gsr is not None:
                            player.games_since_return = gsr + 1
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    continue
                # Hurt today? Countdown starts with the next game they miss.
                if getattr(player, 'injured_today', False):
                    player.injured_today = False
                    continue
                # Rehab setback? (staff-modified; additive -- the old code was
                # a pure countdown)
                if _inj is not None:
                    try:
                        _added = _inj.roll_setback(player, team)
                    except Exception:
                        _added = 0
                    if _added:
                        try:
                            player.games_remaining_injured = (
                                getattr(player, 'games_remaining_injured', 0)
                                or 0) + _added
                            if (hasattr(self, 'user_team')
                                    and team == self.user_team
                                    and hasattr(self, 'news_log')):
                                self.news_log.append({
                                    'date': self.current_date,
                                    'story': (
                                        f"🏥 Setback: {player.first_name} "
                                        f"{player.last_name} "
                                        f"({player.injury_type}) -- out "
                                        f"{_added} more games.")})
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                remaining = getattr(player, 'games_remaining_injured', 0) or 0
                if remaining <= 0:
                    # BUG-026: seeded injuries (database_generator flags
                    # is_injured=True with no countdown left) arrive here
                    # with a zero counter. An injury with no games remaining
                    # is over -- heal instead of stranding the player
                    # sidelined forever (the decrement branch below only
                    # fires on positive counters).
                    self._heal_injured_player(team, player, _inj)
                    continue
                if remaining > 0:
                    player.games_remaining_injured = remaining - 1
                    # In-season stat honesty: every countdown tick is a game
                    # missed. (These were seeded at generation, never updated.)
                    try:
                        player.days_missed = (
                            getattr(player, 'days_missed', 0) or 0) + 1
                        player.career_games_missed = (
                            getattr(player, 'career_games_missed', 0) or 0) + 1
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                    if player.games_remaining_injured <= 0:
                        self._heal_injured_player(team, player, _inj)
            # IR/LTIR (ir_system.py, Muck 2026-10-02): AI GMs stash their
            # long-term injuries and activate the healed, same as a human
            # would. User team is managed by the player. Never raises.
            # R6: when scripted compliance can't free the room (no safe
            # move), the stuck player is REPORTED via a news item -- a
            # healed player may never sit on LTIR silently.
            try:
                import game_classes as _gc_ir
                if not _gc_ir.is_human_managed(team):
                    import ir_system as _irs
                    _ir_done = _irs.ai_manage_ir(
                        team, getattr(self, 'current_date', None))
                    try:
                        self._report_ltir_stuck(
                            team, (_ir_done or {}).get("ltir_still_parked"))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # F2 (Copilot PR #13): AI IR management runs for ALL AI clubs
        # daily, not just teams that played. The injury countdown above
        # stays game-based, but a healed parked player must be
        # activated/reported every day -- not wait for the next game
        # (e.g. after a trade makes activation affordable on an off-day).
        if teams_played is not None:
            try:
                _played = set(teams_played or [])
            except Exception:
                _played = set()
            for team in (getattr(self, 'league', None) and
                         getattr(self.league, 'teams', None) or []):
                try:
                    import game_classes as _gc_ir2
                    if (getattr(team, 'team_name', None) in _played
                            or _gc_ir2.is_human_managed(team)):
                        continue
                    import ir_system as _irs2
                    _ir_done2 = _irs2.ai_manage_ir(
                        team, getattr(self, 'current_date', None))
                    try:
                        self._report_ltir_stuck(
                            team, (_ir_done2 or {}).get("ltir_still_parked"))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    continue

    def _process_suspension_service(self, teams_played=None):
        """Tick down DoPS suspensions once per GAME PLAYED (not per day).

        Mirrors _process_injury_recovery exactly: only players whose team
        played today serve a game, and a suspension issued after today's
        game (suspended_today) starts counting with the next one. At zero
        the player is eligible again. Never raises.
        """
        teams_played = self._played_team_names(teams_played)
        try:
            for team in self.league.teams:
                if teams_played is not None and team.team_name not in teams_played:
                    continue
                for player in team.roster:
                    try:
                        remaining = getattr(player, 'suspension_games_remaining', 0) or 0
                        if remaining <= 0:
                            continue
                        # Suspended after today's game? Service starts with
                        # the next game they miss.
                        if getattr(player, 'suspended_today', False):
                            player.suspended_today = False
                            continue
                        player.suspension_games_remaining = remaining - 1
                        if player.suspension_games_remaining <= 0:
                            player.suspension_games_remaining = 0
                            player.suspension_reason = ""
                            # Notify if it's the user's team
                            if hasattr(self, 'user_team') and team == self.user_team:
                                if hasattr(self, 'news_log'):
                                    self.news_log.append({'date': self.current_date, 'story': f"✅ {player.first_name} {player.last_name} has served his suspension and is eligible to return."})
                    except Exception:
                        continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _process_monthly_development(self):
        """Run monthly player development for all players league-wide.
        
        Young players grow toward potential; veterans decline with age.
        Notable changes for the user's team get logged as news.
        """
        if getattr(self, '_dev_engine', None) is None:
            self._dev_engine = PlayerDevelopmentEngine()
        
        notable = []
        for team in self.league.teams:
            # Assistant coaches: effectiveness drifts with results, mesh and
            # shelf life (icons exempt -- legacy cemented); the room feels it
            # through morale. See assistant_coaches.
            try:
                import assistant_coaches as _ac
                _st = (getattr(self.league, "standings", None) or {}).get(
                    getattr(team, "team_name", ""), {}) or {}
                _g = ((_st.get("W", 0) or 0) + (_st.get("L", 0) or 0)
                      + (_st.get("OTL", 0) or 0))
                _wp = (((_st.get("W", 0) or 0)
                        + 0.5 * (_st.get("OTL", 0) or 0)) / _g) if _g else None
                for _line in _ac.assistants_monthly_tick(team, win_pct=_wp):
                    if team == self.user_team:
                        notable.append("\U0001f4cb " + _line)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Staff morale audit (2026-09-30): morale is a living system now
            # -- drifts toward its target from results, job security,
            # contract, ambition fit, controversy. See staff_morale.
            try:
                import staff_morale as _sm
                _sm_ctx = None
                if team == self.user_team:
                    _bd = getattr(getattr(self, "career", None),
                                  "board", None)
                    if _bd is not None:
                        _sm_ctx = {"board_confidence":
                                   getattr(_bd, "confidence", None)}
                for _line in _sm.staff_morale_tick(
                        team, win_pct=_wp, ctx=_sm_ctx):
                    if team == self.user_team:
                        notable.append("\U0001f4cb " + _line)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Lane C 4th pass: ahl_roster included -- AHL players
            # train monthly too; excluding them taxed exactly the
            # farm path the pipeline routes prospects through.
            for roster_name in ('roster', 'ahl_roster', 'prospects'):
                for player in getattr(team, roster_name, []) or []:
                    # team= enables the archetype/system coaching
                    # dimensions (additive; legacy formula unchanged).
                    changes = self._dev_engine.process_monthly_development(
                        player, coach=getattr(team, 'head_coach', None),
                        team=team)
                    # Item 8: season star counts nudge development -- young
                    # players starring break out, starring veterans resist
                    # decline. Additive wrapper around the engine (its
                    # internals are untouched); with no stars this is a
                    # no-op. Merged before the empty-check so a star-only
                    # month still flows into archetype refresh + news.
                    try:
                        from star_development import (
                            apply_star_monthly_nudge as _star_nudge)
                        _star_deltas = _star_nudge(player, changes)
                        for _a, _c in _star_deltas.items():
                            changes[_a] = changes.get(_a, 0) + _c
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    if not changes:
                        continue
                    # Refresh archetype as attributes develop (e.g. prospect
                    # grows into a Power Forward)
                    try:
                        from player_archetypes import refresh_archetype
                        old_arch = getattr(player, 'archetype', None)
                        new_arch = refresh_archetype(player)
                        if (team == self.user_team and old_arch and
                                new_arch != old_arch and
                                not str(new_arch).startswith('Depth') and
                                'Backup' not in str(new_arch)):
                            notable.append(
                                f"🏒 {player.first_name} {player.last_name} "
                                f"has developed into a {new_arch}"
                            )
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # Track meaningful growth for user's team
                    if team == self.user_team:
                        ups = {a: c for a, c in changes.items() if c >= 2}
                        for attr, delta in ups.items():
                            notable.append(
                                f"📈 {player.first_name} {player.last_name} "
                                f"{attr.replace('_', ' ')} +{delta} (now {getattr(player, attr)})"
                            )
        
        # Cap news spam; show the most interesting ones
        for story in notable[:5]:
            if hasattr(self, 'news_log'):
                self.news_log.append({'date': self.current_date, 'story': story})
        if notable:
            print(f"📈 Monthly development: {len(notable)} notable improvements")



    def _validate_contract_terms(self, person, salary, years, extension=False,
                                   team=None):
        """Shared signing gates for every contract path (offer window,
        inbox counter-accept, MP). Returns (ok, error_message).

        One rulebook: new-CBA league-minimum salary (season-aware:
        $850k in 2026-27 rising to $1M by 2029-30), 20%-of-live-cap
        maximum, 7/6-year max term (new CBA: 7 to re-sign, 6 externally),
        live-cap budget check on CENTRAL cap accounting (not the stale
        Team.payroll / $92M PLAYER_BUDGET constant, which blocked legal
        spending up to the real cap), and the draft-eligibility lock.
        Existing contracts are grandfathered -- the minimum and term
        limits gate NEW deals only.
        """
        try:
            from salary_cap_system import league_minimum_salary as _min_fn
            _sy = getattr(getattr(self, 'league', None), 'season_year', None)
            min_salary = _min_fn(_sy)
        except Exception:
            min_salary = 775_000
        _cap_sys = getattr(getattr(self, 'league', None),
                           'salary_cap_system', None)
        _live_cap = _cap_sys.current_cap if _cap_sys else SALARY_CAP
        max_salary = int(0.20 * _live_cap)
        try:
            from salary_cap_system import max_contract_term as _mct
            max_years = _mct(extension)
        except Exception:
            max_years = 7 if extension else 6
        _team = team if team is not None else getattr(self, "user_team", None)

        try:
            salary = int(salary)
        except Exception:
            return False, "Invalid salary."
        try:
            years = int(years)
        except Exception:
            return False, "Invalid term."

        if salary < min_salary:
            return False, f"Minimum salary is ${min_salary:,}."
        if salary > max_salary:
            return False, f"Maximum salary is ${max_salary:,}."
        if years < 1 or years > max_years:
            return False, f"Maximum contract length is {max_years} years."

        # Budget check on the central cap charge (waiver shed, retention,
        # burial, dead cap all accounted). Extensions replace the player's
        # existing hit rather than stacking on top of it.
        try:
            # Day-gate basis: gate charge vs cap + LTIR relief (fillers
            # exempt, buried/dead counted). Total-charge vs bare cap
            # blocked legal LTIR signings and priced extensions at
            # salary only (stale bonus ignored).
            from salary_cap_system import (gate_charge as _gc_v,
                                           effective_ceiling as _ec_v,
                                           player_aav as _paav_v)
            _charge = int(_gc_v(_team)) if _team is not None else 0
            _ceiling = int(_ec_v(_team)) if _team is not None else _live_cap
            if extension:
                _cur = getattr(person, "__dict__", {}).get(
                    "_pre_offer_salary")
                if _cur is None:
                    _charge -= int(_paav_v(person) or 0)
                else:
                    _c = getattr(person, "contract", None)
                    _charge -= max(0, int(_cur or 0)
                                   + int(getattr(_c, "signing_bonus", 0) or 0)
                                   - int(getattr(person, "retained_amount", 0) or 0))
            _pending_ext = bool(
                extension and getattr(person, "contract", None) is not None
                and int(getattr(person.contract, "years_remaining", 0)
                        or 0) >= 1)
            if not _pending_ext and _charge + salary > _ceiling:
                return False, ("This contract would put the club over "
                               f"the ${_ceiling:,} effective cap ceiling.")
        except Exception:
            return False, "Could not verify cap compliance."

        # Board-consequence gate (lane4): consequence_terms() was
        # display-only -- a frozen board (confidence <20) still
        # approved a $17M signing. Now enforced for the USER club
        # only (AI/MP-peer clubs have no user board): frozen/sacked
        # approves nothing above the league minimum; confidence <40
        # cuts the board-approved ceiling to 75% of the cap ceiling;
        # 40-69 requires approval, refused for marquee deals above
        # 15% of the cap. Exemptions keep the club operable: minimum-
        # salary fillers always sign (roster completion / cap floor),
        # and an extension that does not raise the player's AAV is
        # not new spending. Fail-closed like the cap check above.
        _user_team = getattr(self, "user_team", None)
        # MP exemption: the board is a single-player career system;
        # gating the host's own club in a multiplayer session would
        # handicap one manager against every peer.
        _is_user_club = _team is not None and _user_team is not None \
            and getattr(self, "mp_host", None) is None and (
            _team is _user_team
            or getattr(_team, "team_name", None)
            == getattr(_user_team, "team_name", None))
        if _is_user_club:
            try:
                _board = getattr(getattr(self, "career", None),
                                 "board", None)
                _terms = _board.consequence_terms() if _board else None
            except Exception:
                return False, "Could not verify board approval."
            if _terms and (_terms.get("frozen")
                           or _terms.get("approval_required")):
                _mult = float(_terms.get("spending_multiplier", 1.0))
                # Floor compliance overrides the board: the floor is a
                # hard league rule and the day can't advance under it,
                # so a frozen board approving only league-minimum
                # fillers deadlocked a club short by more than its open
                # roster spots could fill at the minimum (Chris
                # playtest) -- it could neither sign to the floor nor
                # play games to win the board back. A signing that
                # closes the shortfall (one minimum of overshoot for
                # the roster spot it takes) is league-mandated, not
                # discretionary spending; anything beyond that still
                # needs the board. Extensions don't count: a pending
                # extension doesn't raise this season's payroll.
                _floor_short = 0
                if not extension:
                    try:
                        from salary_cap_system import cap_breakdown as _cbd
                        _bd = _cbd(_team)
                        if _bd.get("under_floor"):
                            _floor_short = max(
                                0, int(_bd.get("floor", 0))
                                - int(_bd.get("total", 0)))
                    except Exception:
                        _floor_short = 0
                _floor_max = _floor_short + min_salary
                _exempt = salary <= min_salary or (
                    _floor_short > 0 and salary <= _floor_max)
                if extension and not _exempt:
                    try:
                        from salary_cap_system import player_aav as _paav_b
                        _exempt = salary <= int(_paav_b(person) or 0)
                    except Exception:
                        _exempt = False
                if not _exempt:
                    _conf = getattr(_board, "confidence", 0)
                    _floor_hint = (
                        f" The club is ${_floor_short:,} under the "
                        f"salary floor, so a signing up to "
                        f"${_floor_max:,} AAV is approved for floor "
                        "compliance." if _floor_short > 0 else "")
                    if _terms.get("frozen"):
                        return False, (
                            "The board has frozen spending (confidence "
                            f"{_conf:.0f}/100): no new contract above "
                            f"the ${min_salary:,} league minimum will "
                            "be approved. Win back the board first."
                            + _floor_hint)
                    if _mult < 1.0:
                        _approved = max(int(_ceiling * _mult),
                                        _charge + min_salary,
                                        _charge + _floor_max)
                        if _charge + salary > _approved:
                            return False, (
                                "The board has cut the approved budget "
                                f"to {_mult:.0%} (confidence "
                                f"{_conf:.0f}/100): this deal takes the "
                                f"club to ${_charge + salary:,}, over "
                                f"the ${_approved:,} board-approved "
                                "ceiling." + _floor_hint)
                    elif salary > 0.15 * _live_cap:
                        return False, (
                            "Board approval required (confidence "
                            f"{_conf:.0f}/100) and refused for a "
                            f"marquee ${salary:,} AAV -- over 15% of "
                            "the cap. A smaller deal, or a stronger "
                            "board position, gets approved."
                            + _floor_hint)

        # Board player-budget gate (Item 4): the board's cash envelope
        # binds the user club too. A signing whose incremental cash
        # takes organizational cash over team.player_budget is refused
        # with the numbers named. Same exemptions as the confidence
        # gate: league-minimum fillers, cap-floor compliance, and an
        # extension that does not raise the player's AAV. MP exempt
        # (single-player career system, as above).
        if _is_user_club:
            try:
                import club_finances as _cf_board
                _room = _cf_board.board_room(_team)
            except Exception:
                _room = None
            if _room is not None:
                _incremental = salary
                if extension:
                    try:
                        from salary_cap_system import player_aav as _paav_cf
                        _incremental = salary - int(_paav_cf(person) or 0)
                    except Exception:
                        _incremental = salary
                _floor_short_cf = 0
                if not extension:
                    try:
                        from salary_cap_system import cap_breakdown as _cbd_cf
                        _bd_cf = _cbd_cf(_team)
                        if _bd_cf.get("under_floor"):
                            _floor_short_cf = max(
                                0, int(_bd_cf.get("floor", 0))
                                - int(_bd_cf.get("total", 0)))
                    except Exception:
                        _floor_short_cf = 0
                _exempt_cf = salary <= min_salary or _incremental <= 0 or (
                    _floor_short_cf > 0
                    and salary <= _floor_short_cf + min_salary)
                if not _exempt_cf and _incremental > _room:
                    _budget_cf = int(getattr(_team, "player_budget", 0) or 0)
                    return False, (
                        f"The board's player budget is ${_budget_cf:,} "
                        f"and the club has ${_room:,} of room left -- "
                        f"this ${salary:,} AAV deal does not fit. Shed "
                        f"cash, raise revenue (Finances > Club "
                        f"Finances pricing), or wait for next season's "
                        f"budget.")

        # Draft lock: a draft-eligible player can't be signed as a free
        # agent -- that would sidestep the draft. Extensions (already under
        # club control) are unaffected.
        if not extension:
            try:
                from draft_generator import player_locked_by_draft as _locked
                if _locked(person):
                    return False, (
                        f"{getattr(person, 'full_name', 'This player')} is "
                        f"eligible for the upcoming NHL Entry Draft and "
                        f"can't be signed as a free agent. Draft him -- "
                        f"don't sidestep the rules.")
            except Exception:
                # Fail closed (lane4): a broken draft-lock check used
                # to sign anyway, sidestepping the draft silently.
                return False, "Could not verify draft eligibility."
        return True, ""

    # ------------------------------------------------------------------
    # AHL call-up (extracted from HockeyManagerGUI — UI-agnostic)
    # ------------------------------------------------------------------
    # -- Presser / team-talk / instruction (ported from Tk main.py;
    # native inbox called these on GameManager and silently failed) --
    # ------------------------------------------------------------------
    # Inbox one-shot guards (SP): the inbox screen hides buttons once a
    # decision is spent, but the engine entry points below are also
    # reached by the Assistant GM delegate, sim-to-date, stale/duplicate
    # message copies and double-clicks. Every guard therefore reads the
    # PERSISTED message state (action_done / action_data decided /
    # answered / talk_chosen -- all EmailMessage dataclass fields saved
    # via to_dict), never an in-memory set, so a save/reload cannot
    # re-arm a spent decision. Resolving also syncs the spent state to
    # duplicate copies of the same decision already sitting in the
    # inbox, so a copy cannot re-fire it; a legitimately re-issued
    # decision arriving later is a fresh message and stays live.
    # ------------------------------------------------------------------
    @staticmethod
    def _inbox_identity(message):
        """Identity of the underlying decision, for duplicate sync."""
        at = getattr(message, "action_type", None)
        data = getattr(message, "action_data", None) or {}
        if not isinstance(data, dict):
            data = {}
        cards = data.get("cards")
        if isinstance(cards, list) and cards:
            ident = ("cards", tuple(sorted(
                str(c.get("player_id")) for c in cards
                if isinstance(c, dict))))
        elif isinstance(data.get("offers"), list) and data.get("offers"):
            ident = ("offers", tuple(sorted(
                str(o.get("staff_id")) for o in data["offers"]
                if isinstance(o, dict))))
        elif data.get("negotiation_id") is not None:
            ident = ("negotiation", str(data.get("negotiation_id")))
        elif at == "media_fine_response":
            ident = ("fine", str(data.get("fine_name", "")),
                     str(data.get("fine_team", "")),
                     str(data.get("fine_date", ""))[:10])
        elif data.get("player_id") is not None:
            ident = ("player", str(data.get("player_id")),
                     str(data.get("asking_price", "")),
                     str(data.get("years", "")),
                     str(data.get("award_aav", "")),
                     str(data.get("aav", "")),
                     str(data.get("offering_team_name", "")))
        else:
            ident = ("mail", str(getattr(message, "subject", "") or ""),
                     str(data.get("game_date", "")))
        return (at, ident)

    def _inbox_copies(self, message):
        """Duplicate copies of this decision in the user inbox."""
        try:
            inbox = getattr(getattr(self, "user_team", None),
                            "inbox", None)
            msgs = list(getattr(inbox, "messages", None) or [])
        except Exception:
            return []
        key = self._inbox_identity(message)
        return [m for m in msgs
                if m is not message
                and self._inbox_identity(m) == key]

    def _sync_inbox_copies(self, message, mutate):
        """Apply ``mutate(copy)`` to duplicate copies (best-effort)."""
        for copy_msg in self._inbox_copies(message):
            try:
                mutate(copy_msg)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def retire_inbox_duplicates(self, message):
        """Mark duplicate copies of a resolved decision done."""
        def _retire(copy_msg):
            copy_msg.action_done = True
        self._sync_inbox_copies(message, _retire)

    def _claim_inbox_card(self, message, key, value, items_key,
                          id_key):
        """One-shot claim for a multi-card decision (RFA / buyout /
        staff). Returns the message data dict when this card is still
        live and has now been claimed (decided recorded + synced to
        duplicate copies BEFORE any effect runs, so a crash/reload
        mid-effect cannot re-arm it), or None when the card is already
        decided, the message is done, or the id is not one of the
        cards the message actually offered (the message is the
        authorization -- it cannot decide anyone it did not name)."""
        if getattr(message, "action_done", False):
            return None
        data = getattr(message, "action_data", None) or {}
        if not isinstance(data, dict):
            return None
        items = data.get(items_key) or []
        offered = {str(c.get(id_key)) for c in items
                   if isinstance(c, dict)}
        # A message carrying its card list (even an empty one -- the
        # "no buyout candidates" mail) authorizes only named ids.
        # Only a legacy message with no card list at all falls back
        # to decided-only guarding.
        if items_key in data and str(key) not in offered:
            return None
        decided = data.get("decided") or {}
        if not isinstance(decided, dict):
            decided = {}
        if str(key) in decided:
            return None
        decided[str(key)] = value
        data["decided"] = decided
        message.action_data = data
        if items and len(decided) >= len(items):
            message.action_done = True

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            cdecided = cdata.get("decided") or {}
            if not isinstance(cdecided, dict):
                cdecided = {}
            cdecided.setdefault(str(key), value)
            cdata["decided"] = cdecided
            copy_msg.action_data = cdata
            citems = cdata.get(items_key) or []
            if citems and len(cdecided) >= len(citems):
                copy_msg.action_done = True
        self._sync_inbox_copies(message, _sync)
        return data

    def _career_apply_press_answers(self, answers, kind,
                                    morale_used=None):
        """Apply presser answer effects; returns morale delta applied.

        ``morale_used`` is the signed morale already applied by this
        presser (answers arrive one question at a time): the whole
        presser is capped at +-3 total, not +-3 per question -- a
        six-question post-match presser paid +6 before this."""
        if not answers:
            return 0
        team = self.user_team
        total_morale = sum(a.get("morale_effect", 0) or 0 for a in answers)
        total_board = sum(a.get("board_effect", 0) or 0 for a in answers)
        total_fan = sum(a.get("fan_effect", 0) or 0 for a in answers)
        _delta = max(-3, min(3, total_morale))
        if morale_used is not None:
            _used = max(-3, min(3, morale_used))
            _delta = max(-3, min(3, _used + _delta)) - _used
        if _delta and team is not None:
            # Scale with the answers (+-1 each), capped: the old
            # flat +-5 per call paid +5 roster morale per question
            # when bundle answers applied one at a time.
            for pl in (getattr(team, "roster", []) or []):
                m = getattr(pl, "morale", 70) or 70
                pl.morale = max(1, min(100, m + _delta))
        if total_board:
            fn = getattr(getattr(getattr(self, "career", None), "board", None),
                         "apply_press_board_effect", None)
            if callable(fn):
                try:
                    fn(total_board, self.current_date.isoformat())
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        if total_fan and team is not None:
            try:
                from fan_sentiment import nudge_fan_sentiment
                nudge_fan_sentiment(team, total_fan * 2.5,
                                    reason=f"presser ({kind}): {total_fan:+d}",
                                    current_date=self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            hist = getattr(self.career, "press_history", None)
            if hist is None:
                self.career.press_history = hist = []
            hist.append({"date": self.current_date.isoformat(),
                         "type": kind,
                         "summary": f"{kind}: " + "; ".join(
                             a.get("label", "") for a in answers)})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return _delta if team is not None else 0

    def _presser_route_mp(self, ans, kind, message=None, q_index=None,
                          ans_index=None):
        """True if MP client mode routed the answer to the host. The
        message/question/answer ids let the host verify the answer
        against its canonical inbox copy and enforce one-shot."""
        try:
            if not self._mp_client_mode():
                return False
            from mp_routes import _mp_route as _route
            _a = {k: ans.get(k) for k in
                  ("label", "morale_effect", "board_effect", "fan_effect")
                  if isinstance(ans, dict)}
            _params = {"answers": [_a], "kind": kind}
            if message is not None:
                _params["message_id"] = str(getattr(message, "id", ""))
            if q_index is not None:
                _params["q_index"] = int(q_index)
            if ans_index is not None:
                _params["ans_index"] = int(ans_index)
            return bool(_route(self, "press_conference", _params))
        except Exception:
            return False

    def _answer_bundle_presser(self, message, q_index, ans_index):
        try:
            data = message.action_data or {}
            # One-shot: an answered (or skipped) question never applies
            # its morale/board/fan effects twice.
            answered = data.get("presser_answered") or []
            if data.get("presser_skipped") or (
                    0 <= q_index < len(answered) and answered[q_index]):
                reactions = data.get("presser_reactions") or {}
                return str(reactions.get(q_index,
                                         reactions.get(str(q_index), ""))
                           or "")
            ans = data["presser"][q_index]["answers"][ans_index]
            # Claim before applying: persisted answered state is the
            # guard, so it must land even if the effect path raises.
            while len(answered) <= q_index:
                answered.append(False)
            answered[q_index] = True
            data["presser_answered"] = answered
            message.action_data = data
            routed = self._presser_route_mp(ans, "pre-match", message,
                                        q_index, ans_index)
            if not routed:
                _used = data.get("presser_morale_applied", 0) or 0
                data["presser_morale_applied"] = _used + \
                    self._career_apply_press_answers(
                        [ans], "pre-match", morale_used=_used)
            reaction = ans.get("reaction", "")
            data.setdefault("presser_reactions", {})[q_index] = reaction
            message.action_data = data
            self._sync_presser_copies(message, "presser_answered",
                                      "presser_reactions")
            return reaction or ("Answer sent -- host applies it."
                                if routed else "")
        except Exception as e:
            print(f"Bundle presser answer error (non-fatal): {e}")
            return ""

    def _sync_presser_copies(self, message, answered_key, reactions_key):
        """Sync answered/reaction state to duplicate presser copies."""
        data = getattr(message, "action_data", None) or {}

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            cans = list(cdata.get(answered_key) or [])
            for i, done in enumerate(data.get(answered_key) or []):
                while len(cans) <= i:
                    cans.append(False)
                if done:
                    cans[i] = True
            cdata[answered_key] = cans
            creact = cdata.get(reactions_key) or {}
            for k, v in (data.get(reactions_key) or {}).items():
                creact.setdefault(k, v)
            cdata[reactions_key] = creact
            if data.get("presser_skipped"):
                cdata["presser_skipped"] = True
            if data.get("presser_morale_applied") is not None:
                cdata["presser_morale_applied"] = \
                    data["presser_morale_applied"]
            copy_msg.action_data = cdata
        self._sync_inbox_copies(message, _sync)

    def _skip_bundle_presser(self, message):
        try:
            data = message.action_data or {}
            message.action_data = data
            if data.get("presser_skipped"):
                return
            questions = data.get("presser") or []
            answered = data.get("presser_answered") or []
            if questions and len(answered) >= len(questions) \
                    and all(answered):
                return  # already answered in full: nothing to skip
            data["presser_answered"] = [True] * len(questions)
            data["presser_skipped"] = True
            data.setdefault("presser_reactions", {})[-1] = (
                "No comment -- the GM had nothing for the press today.")
            message.action_data = data
            self._sync_presser_copies(message, "presser_answered",
                                      "presser_reactions")
        except Exception as e:
            print(f"Bundle presser skip error (non-fatal): {e}")

    @staticmethod
    def _auto_answer_index(question):
        """Professional default: best combined morale+board+fan, ties
        to the earliest (usually the measured answer)."""
        best_i, best_v = 0, None
        for i, a in enumerate(question.get("answers") or []):
            v = sum(a.get(k, 0) or 0 for k in
                    ("morale_effect", "board_effect", "fan_effect"))
            if best_v is None or v > best_v:
                best_i, best_v = i, v
        return best_i

    def _auto_bundle_presser(self, message):
        """1-click Auto: answer every unanswered pre-match question."""
        data = getattr(message, "action_data", None) or {}
        answered = data.get("presser_answered") or []
        n = 0
        for qi, q in enumerate(data.get("presser") or []):
            if qi < len(answered) and answered[qi]:
                continue
            self._answer_bundle_presser(message, qi,
                                        self._auto_answer_index(q))
            n += 1
        return n

    def _auto_postmatch_presser(self, message):
        data = getattr(message, "action_data", None) or {}
        answered = data.get("answered") or []
        n = 0
        for qi, q in enumerate(data.get("questions") or []):
            if qi < len(answered) and answered[qi]:
                continue
            self._answer_postmatch_presser(message, qi,
                                           self._auto_answer_index(q))
            n += 1
        return n

    def _answer_bundle_team_talk(self, message, opt_index):
        try:
            data = message.action_data or {}
            # One-shot: the talk (morale + sim boost) fires once; a
            # repeat returns the stored reaction, never re-applies.
            if data.get("talk_chosen") is not None:
                return str(data.get("talk_reaction", "") or "")
            opt = data["talk_options"][opt_index]
            try:
                if self._mp_client_mode():
                    from mp_routes import _mp_route as _route
                    _o = {k: opt.get(k) for k in
                          ("label", "text", "boost", "morale", "fit")
                          if isinstance(opt, dict)}
                    # Message + option index let the host claim the
                    # bundle talk one-shot against its canonical copy
                    # (option alone is the manager-hub verb shape).
                    if _route(self, "team_talk", {
                            "option": _o,
                            "message_id": str(
                                getattr(message, "id", "")),
                            "opt_index": int(opt_index)}):
                        data["talk_chosen"] = opt_index
                        data["talk_boost"] = 1.0
                        data["talk_reaction"] = "Talk sent -- host applies it."
                        message.action_data = data
                        self._sync_bundle_choice_copies(message)
                        return data["talk_reaction"]
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Claim before applying (persisted guard state first).
            data["talk_chosen"] = opt_index
            message.action_data = data
            reaction, boost = manager_career.apply_team_talk(
                self.user_team, opt, data.get("talk_context") or {})
            data["talk_boost"] = float(boost)
            data["talk_reaction"] = reaction
            message.action_data = data
            self._sync_bundle_choice_copies(message)
            return reaction
        except Exception as e:
            print(f"Bundle team talk error (non-fatal): {e}")
            return ""

    def _sync_bundle_choice_copies(self, message):
        """Sync talk/instruction choices to duplicate bundle copies."""
        data = getattr(message, "action_data", None) or {}

        def _sync(copy_msg):
            cdata = getattr(copy_msg, "action_data", None) or {}
            if not isinstance(cdata, dict):
                return
            for k in ("talk_chosen", "talk_boost", "talk_reaction",
                      "instruction_chosen"):
                if data.get(k) is not None and cdata.get(k) is None:
                    cdata[k] = data[k]
            copy_msg.action_data = cdata
        self._sync_inbox_copies(message, _sync)

    def _answer_bundle_instruction(self, message, opt_id):
        try:
            data = message.action_data or {}
            # One-shot: the bench's instruction is set once, not
            # swapped after the fact through a stale copy.
            if data.get("instruction_chosen") is not None:
                return
            valid = {o.get("id") for o in (data.get("instruction_options")
                                           or [])}
            if opt_id in valid:
                data["instruction_chosen"] = opt_id
                message.action_data = data
                self._sync_bundle_choice_copies(message)
        except Exception as e:
            print(f"Bundle instruction error (non-fatal): {e}")

    def _answer_postmatch_presser(self, message, q_index, ans_index):
        try:
            data = message.action_data or {}
            # One-shot per question (persisted answered/action_done).
            answered = data.get("answered") or []
            if getattr(message, "action_done", False) or (
                    0 <= q_index < len(answered) and answered[q_index]):
                reactions = data.get("reactions") or {}
                return str(reactions.get(q_index,
                                         reactions.get(str(q_index), ""))
                           or "")
            ans = data["questions"][q_index]["answers"][ans_index]
            kind = str(data.get("kind", "post-match"))
            # Claim before applying.
            while len(answered) <= q_index:
                answered.append(False)
            answered[q_index] = True
            data["answered"] = answered
            if len(answered) >= len(data.get("questions") or []) \
                    and all(answered):
                message.action_done = True
            message.action_data = data
            routed = self._presser_route_mp(ans, kind, message,
                                        q_index, ans_index)
            if not routed:
                _used = data.get("presser_morale_applied", 0) or 0
                data["presser_morale_applied"] = _used + \
                    self._career_apply_press_answers(
                        [ans], kind, morale_used=_used)
            reaction = ans.get("reaction", "")
            data.setdefault("reactions", {})[q_index] = reaction
            message.action_data = data
            self._sync_presser_copies(message, "answered", "reactions")
            if getattr(message, "action_done", False):
                self.retire_inbox_duplicates(message)
            return reaction or ("Answer sent -- host applies it."
                                if routed else "")
        except Exception as e:
            print(f"Post-match presser answer error (non-fatal): {e}")
            return ""

    def call_up_to_nhl(self, player):
        """Recall a player from the AHL roster to the NHL roster.

        Returns (success: bool, message: str|None).
        UI-agnostic: no messagebox, no view updates. Callers handle UI.
        """
        if player is None:
            return False, "No player selected."
        if self._mp_client_mode():
            try:
                from mp_routes import _mp_route as _route
                if _route(self, "call_up",
                          {"player_id": str(getattr(player, "id", ""))}):
                    return True, None
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            import ahl_system as _ahl_gate
            _block = _ahl_gate.ahl_recall_block_reason(player)
        except Exception:
            _block = None
        if _block:
            return False, _block
        # Cap: incremental gate cost (AAV - buried) must fit headroom
        # (LTIR honored). No check here let bulk/AI maintenance recall
        # the user club over the cap nightly.
        try:
            import roster_limits as _rl_cu
            if not _rl_cu._recall_fits_cap(self.user_team, player):
                return False, "Not enough cap space to recall him."
        except Exception:
            return False, "Could not verify cap compliance."
        try:
            self.user_team.ahl_roster.remove(player)
        except (ValueError, AttributeError):
            _log.debug("suppressed exception", exc_info=True)
        try:
            if player not in self.user_team.roster:
                self.user_team.roster.append(player)
            # beta13 laneB: direct-append call-up bypassed
            # Team.add_player -- open the season-history stint anchor
            # or the player's GP seals as zero at EOS.
            try:
                from game_classes import open_stint, _team_abbr_safe
                open_stint(player, _team_abbr_safe(
                    getattr(self.user_team, "team_name", "")))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        except AttributeError:
            return False, "No active roster available."
        try:
            _dr_arr = importlib.import_module("dressing_room")
            _dr_arr.cascade_on_arrival(
                self.user_team, player, how="callup",
                date_str=str(getattr(self, "current_date", "")))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            player.nhl_audition = {
                "goals": getattr(player, "goals", 0) or 0,
                "assists": getattr(player, "assists", 0) or 0,
                "games_played": getattr(player, "games_played", 0) or 0,
            }
        except Exception:
            try:
                player.nhl_audition = None
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return True, None

    def _ui_notify(self, kind, *args, **kwargs):
        """UI notification hook. Overridden by UI subclasses.

        kind: "warning" | "error" | "info" | "contract_result"
             | "ask_game_mode" (returns 'quick'/'watch')
             | "ask_playoffs_mode" (returns bool: True = interactive)
        """
        pass

    # --- UI helper stubs (overridden by UI subclasses) ---
    # These are called by simulate_day and other game logic. The base
    # implementation routes through _ui_notify; UI subclasses override
    # with actual dialog/display implementations.


    # --- UI-compat shims (no-ops on headless GameManager) ---
    # These exist on HockeyManagerGUI; moved methods may call them.
    # Base implementations are safe no-ops; UI subclasses override.
    def update_all_views(self, *args, **kwargs):
        self._ui_notify("update_views")

    def update_news_panel(self, *args, **kwargs):
        pass

    def refresh_next_day_button(self, *args, **kwargs):
        pass

    def after_idle(self, fn, *args, **kwargs):
        """Tk's after_idle: run when idle. Headless: run immediately."""
        try:
            fn(*args, **kwargs)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _show_continue_blockers(self, blockers, *args, **kwargs):
        """Display blocker dialog. UI subclasses override."""
        self._ui_notify("blockers", blockers)

    def _headless_auto_resolve_blockers(self, blockers, max_rounds=3):
        """Headless sims: attempt each blocker's auto_action, then re-check
        get_continue_state(). Returns the remaining blockers (empty when
        everything auto-resolved). Bounded so a broken auto_action can't
        infinite-loop the day. Never raises."""
        try:
            remaining = list(blockers or [])
            for _ in range(max_rounds):
                if not remaining:
                    break
                progressed = False
                still = []
                for b in remaining:
                    auto = (b or {}).get("auto_action") if isinstance(b, dict) else None
                    if auto:
                        try:
                            _label, _cb = auto
                            # An auto_action may explicitly report False =
                            # "no safe move exists" (e.g. the cap auto-fix
                            # when every dollar is locked in untouchable
                            # contracts). That is not progress: don't burn
                            # further rounds re-running a fix that cannot
                            # help. Other actions return None (unchanged).
                            if _cb() is not False:
                                progressed = True
                        except Exception:
                            still.append(b)
                    else:
                        still.append(b)
                # Re-check: auto_actions may have cleared blockers or
                # revealed new ones.
                try:
                    _, fresh = self.get_continue_state()
                except Exception:
                    fresh = still
                remaining = list(fresh or [])
                if not remaining:
                    return []
                if not progressed:
                    break
            return remaining
        except Exception:
            return list(blockers or [])

    def _set_continue_feedback(self, busy, status=""):
        """Update continue button state. UI subclasses override."""
        self._ui_notify("continue_feedback", busy, status)

    def _maybe_open_game_day_bundle(self, *args, **kwargs):
        """Open game day bundle dialog if applicable. UI subclasses override."""
        self._ui_notify("game_day_bundle")
        return False

    def _post_advance_landing(self):
        """Handle post-advance UI landing. UI subclasses override."""
        self._ui_notify("post_advance")

    def _clear_offered_clause(self, person):
        """Staged clause terms are single-use: never leak into a later deal."""
        for _attr in ("offered_clause_kind", "offered_clause_list_size"):
            try:
                if hasattr(person, _attr):
                    delattr(person, _attr)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _execute_waiver_claim(self, player, claiming_team):
        """Complete a waiver claim transfer (shared by AI and user wins).

        Removes the player from his original club, adds him to the
        claiming club, fires the rivalry/dressing-room hooks, resets
        waiver state, and drops the claimant to the bottom of the waiver
        priority order (waiver_logic.note_waiver_claim).
        """
        # Mutation guards (beta7 integration): only a player actually
        # on waivers can be claimed, and never by his own club. The
        # caller already enforces both; the primitive must not trust it.
        if claiming_team is None or not getattr(player, "on_waivers", False):
            return False
        if getattr(claiming_team, "team_name", "") == \
                getattr(player, "team_name", ""):
            return False
        # Injured/IR/LTIR players cannot be claimed (placement is
        # blocked everywhere now; a legacy wire entry must not become
        # a cheap LTIR-relief stash for the claimant).
        if bool(getattr(player, "is_injured", False)) or str(
                getattr(player, "ir_status", "None") or "None") \
                in ("IR", "LTIR"):
            return False
        original_team = next(
            (t for t in self.league.teams
             if t.team_name == player.team_name), None)
        # Remove from EVERY org list of EVERY club (roster/AHL/
        # prospects): a prospect-listed wire player used to stay in
        # his old org AND join the claimant -- a duplicate. Sweeping
        # all clubs also repairs any pre-existing duplicate.
        # Pass8 laneC perf: id-presence precheck before the eq scan.
        # The sweep touches every org list of every club (~192 lists)
        # and `player in _lst` pays a Player.__eq__ call per element
        # (~3% of advance CPU, profile caller-attributed). For exact
        # Player elements __eq__ is True iff ids are equal (identity
        # included), so if no element carries the player's id the
        # original scan cannot match and is skipped; if one does,
        # the original while/remove runs unchanged (duplicate
        # same-id objects, subclass elements all handled exactly).
        # Any element without an id attribute falls back to the
        # original scan. Contract: org lists hold Players; a
        # non-Player element with a custom __eq__ that matches a
        # player whose id it does not carry is outside that contract.
        _pid = getattr(player, "id", None)
        def _sweep(_lst):
            if _pid is not None:
                try:
                    if not any(_e.id == _pid for _e in _lst):
                        return
                except AttributeError:
                    _log.debug("suppressed exception", exc_info=True)
            while player in _lst:
                _lst.remove(player)
        for _t in list(getattr(self.league, "teams", []) or []):
            for _attr in ("roster", "ahl_roster", "prospects"):
                _lst = getattr(_t, _attr, None)
                if isinstance(_lst, list):
                    _sweep(_lst)
        _fa = getattr(self.league, "free_agents", None)
        if isinstance(_fa, list):
            _sweep(_fa)

        # Add to claiming team
        claiming_team.add_player(player)
        player.team_name = claiming_team.team_name

        # Pending claims are spent when they resolve -- fulfilled or
        # beaten by a higher-priority club. The legacy host flag keeps its
        # behavior; client clubs track in player.mp_claim_teams.
        try:
            _user_pending = bool(getattr(player, "user_claim_pending", False))
        except Exception:
            _user_pending = False
        try:
            player.user_claim_pending = False
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            import game_classes as _gc
            _user_won = bool(_gc.is_human_managed(claiming_team))
        except Exception:
            _user_won = bool(getattr(claiming_team, 'is_user_team', False))
        if _user_pending and not _user_won:
            try:
                import waiver_logic as _wl
                _rank = _wl.waiver_priority_rank(
                    self.league, claiming_team, self.current_date)
                self.add_news(
                    f"Your waiver claim for {player.full_name} was beaten "
                    f"by {claiming_team.team_name} "
                    f"(waiver priority #{_rank}).")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            _mp_pending = list(getattr(player, "mp_claim_teams", None) or [])
        except Exception:
            _mp_pending = []
        for _loser in _mp_pending:
            if _loser == getattr(claiming_team, "team_name", ""):
                continue
            try:
                self.add_news(
                    f"{_loser}'s waiver claim for {player.full_name} was "
                    f"beaten by {claiming_team.team_name} (priority order).")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            player.mp_claim_teams = []
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Successful claim: the club drops to the bottom of the waiver
        # priority order (NHL rule -- priority spent).
        try:
            import waiver_logic as _wl
            _wl.note_waiver_claim(self.league, claiming_team)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Rivalry lifecycle: a waiver claim is a transfer -- his
        # personal beefs follow him; ambient noise stays behind.
        try:
            from reputation_system import on_player_transfer as _opt
            _rivs = getattr(getattr(self, "league", None),
                            "rivalries", None)
            if isinstance(_rivs, list):
                _opt(_rivs, player, from_team=original_team,
                     to_team=claiming_team)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Dressing room: the room reacts to WHO arrives, bounded.
        try:
            _dr_arr = importlib.import_module("dressing_room")
            _dr_arr.cascade_on_arrival(
                claiming_team, player, how="waiver claim",
                date_str=str(getattr(self, "current_date", "")))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Reset waiver status
        player.on_waivers = False
        player.waiver_days = 0
        # Claim-and-flip guard: a claimed player cannot be traded by
        # the claiming club for the rest of the season (real CBA:
        # not without first offering him to the other claimants --
        # the game tracks no losing AI claims, so the season block
        # is the enforceable form; trade_engine.trade_vetoes reads
        # this stamp like the offer-sheet-match no-trade year).
        try:
            _season = int(getattr(self.league, "season_year", 0) or 0)
        except Exception:
            _season = 0
        try:
            player.waiver_claimed_from = getattr(
                original_team, "team_name", "") or ""
            player.waiver_claimed_season = _season
            player.waiver_claim_no_trade_until = _season + 1
            # PD-21 claim-and-bury: stamp claim date/club so a direct
            # AHL bury within 30 days requires re-waivers (reversible:
            # exploit_rulings_pd21.CLAIM_BURY_RULE_ENABLED).
            import exploit_rulings_pd21 as _pd21_claim
            _pd21_claim.stamp_waiver_claim(
                player, claiming_team.team_name,
                getattr(self, "current_date", None))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Add to news log
        self.add_news(f"{player.full_name} claimed off waivers by {claiming_team.team_name}.")
        return True

    def decline_contract_counter(self, message):
        """Inbox action: walk away from the agent's counter-offer.

        Engine-side (not just a UI flag flip) so duplicate copies of
        the counter retire too and a stale copy cannot later accept a
        counter the GM already walked away from. One-shot: returns
        False when the decision was already spent."""
        if getattr(message, "action_done", False):
            return False
        message.action_done = True
        self.retire_inbox_duplicates(message)
        return True

    def accept_contract_counter(self, message):
        """Inbox action: accept the agent's counter-offer as-is."""
        # One-shot: a spent counter (accepted, walked away from, or
        # league-rejected) never signs again.
        if getattr(message, "action_done", False):
            return False
        data = message.action_data or {}
        # MP: route to host instead of mutating the snapshot.
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            _pid = str(getattr(self._find_inbox_player(data), "id", ""))
            if _route(self, "extend_contract", {
                    "player_id": _pid,
                    "salary": data.get("asking_price", 0),
                    "years": data.get("years", 1),
            }):
                message.action_done = True
                self.retire_inbox_duplicates(message)
                return True
        person = self._find_inbox_player(data)
        if person is None:
            message.action_done = True
            self.retire_inbox_duplicates(message)
            return False
        asking = data.get("asking_price", 0)
        years = data.get("years", 1)
        extension = data.get("is_extension", False)
        # The counter travels through the same gates as a fresh offer:
        # an agent can't smuggle in a sub-minimum, over-max, over-term,
        # over-cap, or draft-sidestepping deal via the inbox.
        ok, err = self._validate_contract_terms(person, asking, years,
                                                extension=bool(extension))
        if not ok:
            self._inbox_contract_result(
                "rejected", person,
                getattr(person, "full_name", "The player"),
                asking, years, asking, extension,
                clause_kind="none", clause_list_size=10,
                reject_note=(
                    f"The league office rejected {getattr(person, 'full_name', 'the player')}'s "
                    f"counter-offer of ${int(asking):,} x {int(years)} year(s): {err}\n\n"
                    f"Illegal terms can't be filed -- his camp will need to come back "
                    f"with a compliant number."))
            message.action_done = True
            self.retire_inbox_duplicates(message)
            return False
        # Claim the decision before any signing effect: persisted
        # action_done is the one-shot guard, duplicates retire now.
        message.action_done = True
        self.retire_inbox_duplicates(message)
        # The clause the user offered travels with the counter: re-stage it
        # so the signed deal carries the protection, then clear (single-use).
        person.offered_clause_kind = data.get("clause_kind", "none") or "none"
        try:
            person.offered_clause_list_size = int(
                data.get("clause_list_size", 10) or 10)
        except Exception:
            person.offered_clause_list_size = 10
        # UFA consideration period (Muck 2026-10-02): accepting the
        # counter opens a bidding window -- it doesn't sign instantly.
        # Extensions keep the instant path.
        if not extension:
            try:
                import ufa_consideration as _uc
                _cons = _uc.submit_ufa_offer(
                    self, getattr(self, "league", None), person,
                    getattr(self, "user_team", None),
                    asking, years, is_user=True,
                    clause_kind=person.offered_clause_kind,
                    clause_size=person.offered_clause_list_size)
                if _cons is not None:
                    _uc.notify_consideration_started(
                        self, person, asking, years,
                        int(_cons.get("days_left", 4) or 4))
                    self._clear_offered_clause(person)
                    return True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        self._finalize_contract_signing(person, asking, years, asking,
                                        extension)
        self._inbox_contract_result("accepted", person,
                                    getattr(person, "full_name", "The player"),
                                    asking, years, asking, extension,
                                    clause_kind=person.offered_clause_kind,
                                    clause_list_size=
                                    person.offered_clause_list_size)
        self._clear_offered_clause(person)
        return True

    def add_news(self, story):
        """Add a news item to the news log."""
        self.news_log.append({'date': self.current_date, 'story': story})
        # Mirror into the canonical list that save files and multiplayer
        # snapshots carry, so every manager sees the same league lore.
        stories = None
        try:
            gm = getattr(self, 'game_manager', None)
            stories = getattr(gm, 'news_stories', None)
            if stories is None and gm is not None:
                gm.news_stories = stories = []
            if stories is not None:
                d = self.current_date
                stories.append({'date': d.isoformat() if hasattr(d, 'isoformat') else d,
                                'story': story})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Bound the feed: keep the most recent stories so the log (and the
        # save file) can't grow unbounded across seasons.
        try:
            import headlines as _hl
            cap = _hl.NEWS_LOG_CAP
        except Exception:
            cap = 500
        if stories is not None and len(stories) > cap:
            del stories[:len(stories) - cap]
        if len(self.news_log) > cap:
            del self.news_log[:len(self.news_log) - cap]
        # Notify UI to refresh news displays (no-op headless)
        self._ui_notify("news_updated")

    def apply_arbitration_walkaway_decision(self, message, walk_away):
        """Inbox action: walk away from an arbitration award (48h window)."""
        # One-shot: accept-then-walk (or walk-then-accept) through a
        # stale copy must not flip a spent award decision.
        if getattr(message, "action_done", False):
            return False
        # MP: route to the host (authoritative).
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "arbitration_walkaway", {
                    "message_id": str(getattr(message, "id", "")),
                    "walk_away": bool(walk_away)}):
                message.action_done = True
                self.retire_inbox_duplicates(message)
                return True
            return False
        import rfa_system as _rfa
        data = message.action_data or {}
        aav = int(data.get("award_aav", 0) or 0)
        term = int(data.get("term_years", 1) or 1)
        player_id = data.get("player_id")
        # Claim before any effect (persisted guard state first).
        message.action_done = True
        self.retire_inbox_duplicates(message)
        if not walk_away:
            # Accept: sign at the awarded terms.
            person = self._find_inbox_player(data)
            if person is not None:
                c = getattr(person, "contract", None)
                if c is not None:
                    c.salary = aav
                    c.years_remaining = term
        res = _rfa.apply_walk_away(
            self, self.league, self.user_team, player_id, bool(walk_away))
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return bool(res.get("ok"))

    def apply_buyout_decision(self, message, player_id, buyout):
        """Inbox action: buy out (or keep) one flagged contract.

        The message itself is the June 15-30 window authorization, so --
        like the RFA actions -- this does NOT re-check the calendar gate
        in transaction_windows (the user may resolve it after July 1).
        """
        # One-shot per card, claimed (persisted) before any effect:
        # keep-then-buyout and buyout-then-keep flips are spent, and
        # the message only authorizes players it actually flagged.
        data = self._claim_inbox_card(message, player_id, bool(buyout),
                                      "cards", "player_id")
        if data is None:
            return False
        # MP: route to host (buyout_player protocol action exists).
        # The buyout flag MUST ride along: without it the host cannot
        # tell Keep from Buy and bought kept players out.
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "buyout_player", {
                    "player_id": str(player_id),
                    "message_id": str(getattr(message, "id", "")),
                    "buyout": bool(buyout),
            }):
                return True
        import buyout_window as _bw
        ok = False
        if buyout:
            person = self._find_inbox_player({"player_id": player_id})
            team = getattr(self, "user_team", None)
            if person is not None and team is not None \
                    and person in (getattr(team, "roster", None) or []):
                try:
                    season_year = int(data.get("season_year") or
                                     getattr(self.league, "season_year", 2026)
                                     or 2026)
                    total, annual, byears, _rows = _bw.execute_buyout(
                        self.league, team, person,
                        season_year=season_year)
                    ok = True
                    # D4: buying out a star is a board headline.
                    try:
                        import reputation_system as _rs4b
                        _rs4b.note_star_departure(
                            getattr(getattr(self, "career", None),
                                    "board", None), person)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    try:
                        self.add_news(
                            f"✂️ You bought out "
                            f"{getattr(person, 'full_name', 'a player')} "
                            f"(${int(total):,} over {int(byears)} years).")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    ok = False
            else:
                ok = False
        else:
            ok = True  # "Keep" is always a valid decision
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return ok

    def apply_offer_sheet_match_decision(self, message, match):
        """Inbox action: match an offer sheet or take the pick compensation."""
        # One-shot: a spent sheet never re-executes. Not claimed
        # before the effect -- a cap-refused match deliberately
        # leaves the decision open so the GM can take the picks.
        if getattr(message, "action_done", False):
            return False
        # MP: route to the host (authoritative).
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "offer_sheet_match", {
                    "message_id": str(getattr(message, "id", "")),
                    "match": bool(match)}):
                message.action_done = True
                self.retire_inbox_duplicates(message)
                return True
            return False
        import rfa_system as _rfa
        data = message.action_data or {}
        res = _rfa.apply_offer_sheet_match(
            self, self.league, data.get("player_id"), bool(match))
        if res.get("ok"):
            message.action_done = True
            self.retire_inbox_duplicates(message)
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return bool(res.get("ok"))

    def apply_offer_sheet_trade_alt_decision(self, message, accept):
        """Inbox action: accept the sign-and-trade package or take the
        pick compensation on a declined offer sheet."""
        if getattr(message, "action_done", False):
            return False
        # MP: route to the host (authoritative).
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "offer_sheet_trade_alt", {
                    "message_id": str(getattr(message, "id", "")),
                    "accept": bool(accept)}):
                message.action_done = True
                self.retire_inbox_duplicates(message)
                return True
            return False
        import rfa_system as _rfa
        data = message.action_data or {}
        res = _rfa.apply_offer_sheet_trade_alt(
            self, self.league, data.get("player_id"), bool(accept))
        if res.get("ok"):
            message.action_done = True
            self.retire_inbox_duplicates(message)
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return bool(res.get("ok"))

    def apply_rfa_qualifying_decision(self, message, player_id, qualify):
        """Inbox action: extend or decline a qualifying offer for one RFA."""
        # One-shot per card, claimed (persisted) before any effect:
        # qualify/non-tender flips and repeat July-mechanics rolls
        # (offer-sheet / arbitration) through a stale copy are spent.
        if self._claim_inbox_card(message, player_id, bool(qualify),
                                  "cards", "player_id") is None:
            return False
        # MP: route to the host (authoritative); the host marks the
        # canonical message done so the sync retires the buttons.
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "rfa_qualify", {
                    "message_id": str(getattr(message, "id", "")),
                    "player_id": str(player_id),
                    "qualify": bool(qualify)}):
                return True
            return False
        import rfa_system as _rfa
        res = _rfa.apply_qualifying_decision(
            self, self.league, self.user_team, player_id, bool(qualify))
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return bool(res.get("ok"))

    def apply_staff_renewal_decision(self, message, staff_id, years):
        """Inbox action: re-sign an expired staffer (years=1/2/3) or let
        him walk to the free-agent pool (years=None).

        The D5 tick held him employed pending this decision, so the club
        is never caught short mid-decision; a walked head coach triggers
        the in-house promote fallback, exactly like the automatic path.
        """
        # One-shot per offer, claimed (persisted) before any effect:
        # a repeat cannot flip re-sign/walk or rewrite the record.
        if self._claim_inbox_card(message, staff_id, years,
                                  "offers", "staff_id") is None:
            return False
        # MP: route to the host (authoritative).
        if self._mp_client_mode():
            from mp_routes import _mp_route as _route
            if _route(self, "staff_renew", {
                    "message_id": str(getattr(message, "id", "")),
                    "staff_id": str(staff_id),
                    "years": years}):
                return True
            return False
        import staff_renewals as _sr
        try:
            ok, lines = _sr.apply_renewal_decision(
                self.league, staff_id, years)
        except Exception:
            ok, lines = False, []
        for _ln in lines or []:
            try:
                _emo = "✍️ " if years else "🚶 "
                self.add_news(_emo + str(_ln))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return ok

    def calculate_player_value(self, player, perceiver_team=None):
        """Trade value priced on the PERCEIVING club's belief registry.

        Structural pass 4 lane C: this read the sealed true overall +
        consensus grade (audit2 known belief violation).  It now
        delegates to market_value.calculate_player_value -- the same
        curve shape, belief overall (own roster exact, other clubs'
        players through the perceiver's scouts, no perceiver = league
        book) and per-perceiver potential grade through the grade
        ladder.  Callers that decide for a club must pass it as
        perceiver_team; the default is the shared league book, never
        truth."""
        from market_value import calculate_player_value as _belief_value
        try:
            _live_cap = self.get_live_cap()
        except Exception:
            _live_cap = None
        return _belief_value(player, team=perceiver_team,
                             live_cap=_live_cap)

    def get_continue_state(self):
        """Football Manager-style continue state.

        Returns (label, blockers):
          - ("Continue", [blockers]) when pressing tasks must be completed
            before the day can advance.
          - ("Next Day", []) when the day can advance freely.

        Each blocker is a dict with 'id', 'title', 'detail' and an optional
        'action' tuple (button label, callable) that takes the user to the
        blocking task. Only REAL systems in this codebase are checked --
        nothing is invented.
        """
        # Timing for web UI performance debugging (2026-10-06)
        import time as _time
        _t_start = _time.time()
        def _tlog(_label):
            try:
                print(f"[blocker-timing] {_label}: {_time.time() - _t_start:.2f}s")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        blockers = []
        gm = getattr(self, 'game_manager', None)
        _tlog('start')
        def _fail_closed(_name, _exc):
            # S2-3: a compliance gate that crashes must block the day
            # loudly, never fail open silently.
            print(f"[continue-gate] {_name} check FAILED "
                  f"({type(_exc).__name__}: {_exc}); failing closed")
            blockers.append({
                'id': f'compliance_check_failed_{_name}',
                'title': f'Compliance check failed: {_name}',
                'detail': (f"The {_name} compliance check errored "
                           f"({type(_exc).__name__}: {_exc}), so the day "
                           "cannot advance until it can be verified. "
                           "This is a bug -- please report it."),
            })
        # The one hard day-advancement blocker in the codebase: an active
        # fantasy draft must be finished before the calendar can move.
        if gm is not None and getattr(gm, 'pending_fantasy_draft', False):
            blockers.append({
                'id': 'fantasy_draft',
                'title': 'Fantasy draft in progress',
                'detail': ('You must complete the fantasy draft before '
                           'advancing the day.'),
                'action_id': 'fantasy_draft',
                'action_label': 'Open Fantasy Draft',
            })
        _tlog('fantasy_draft_done')
        # DRAFT AGENCY (Muck 2026-10-02): a parked entry draft with unmade
        # user picks blocks the day -- the rebuild's keystone moment never
        # auto-resolves. The action opens the war room directly.
        try:
            _lg = getattr(self, 'league', None)
            _sess = getattr(_lg, 'entry_draft_session', None) if _lg else None
            if _sess is not None:
                try:
                    from draft_night import EntryDraftSession as _EDS
                    _is_sess = isinstance(_sess, _EDS)
                except Exception:
                    _is_sess = False
                if _is_sess and not _sess.is_complete():
                    try:
                        _ut = getattr(self, 'user_team', None)
                        _uname = getattr(_ut, 'team_name', '') if _ut else ''
                    except Exception:
                        _uname = ''
                    _upicks = []
                    if _uname:
                        try:
                            _made = {int(p.get('overall', -1))
                                     for p in (_sess.picks or [])}
                        except Exception:
                            _made = set()
                        for _slot in (_sess.slots or []):
                            try:
                                if (str(_slot.get('owner', '')) == _uname
                                        and int(_slot.get('overall', -1))
                                        not in _made):
                                    _upicks.append(int(_slot.get('overall')))
                            except Exception:
                                continue
                    if _upicks:
                        _upicks.sort()
                        _ed_blocker = {
                            'id': 'entry_draft',
                            'title': 'Entry draft awaiting your picks',
                            'detail': (
                                f"You hold {len(_upicks)} pick"
                                f"{'s' if len(_upicks) != 1 else ''} in the "
                                f"{getattr(_sess, 'year', '')} NHL Entry Draft "
                                f"(first: #{_upicks[0]} overall). Make them "
                                f"in the war room, Sim Pick via your head "
                                f"scout, or delegate the draft to your "
                                f"Assistant GM (your queue is honoured "
                                f"first). Picks are never made for you "
                                f"without that explicit delegate."),
                            'action_id': 'entry_draft',
                            'action_label': 'Open Draft War Room',
                        }
                        # Delegate/headless auto_action is attached by
                        # assistant_gm_delegate.attach_auto_actions below
                        # (queue first, then Assistant GM recommendation;
                        # AI clubs via the war room's sim-pick logic).
                        # The old headless closure called
                        # resume_entry_draft_session(force_complete=True),
                        # a kwarg that function does not accept -- it
                        # could only ever raise.
                        blockers.append(_ed_blocker)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        _tlog('entry_draft_done')
        # Salary cap compliance: an over-cap roster must shed salary before
        # the day can advance (real NHL rule -- rosters must be cap-compliant).
        try:
            cap_blocker = self._cap_compliance_blocker()
            if cap_blocker:
                blockers.append(cap_blocker)
        except Exception as _e:
            _fail_closed('salary_cap', _e)
        _tlog('salary_cap_done')
        # R6 (LTIR phantom relief, 2026-10-14): a healed player cannot bank
        # relief by sitting on LTIR -- the day can't advance until he's
        # activated (club made compliant) or the club sheds the room to
        # bring him back. Guarded import so an ir_system bug can never
        # break day advancement.
        try:
            _ltir_blocker = self._ltir_compliance_blocker()
            if _ltir_blocker:
                blockers.append(_ltir_blocker)
        except Exception as _e:
            _fail_closed('ltir', _e)
        _tlog('ltir_compliance_done')
        # D46 (Wave B): the salary floor is a hard league rule -- the day
        # can't advance while the club sits under it.
        try:
            floor_blocker = self._floor_compliance_blocker()
            if floor_blocker:
                blockers.append(floor_blocker)
        except Exception as _e:
            _fail_closed('salary_floor', _e)
        _tlog('salary_floor_done')
        # R1 (roster limits, true NHL): the 23-man active max and the
        # dressed-lineup minimum (18+2) are hard day gates for the user --
        # the AI side is kept compliant by ai_roster_compliance. The 50 SPC
        # total is advisory only (Chris's call 2026-10-02): only cap +
        # active roster block games. Guarded
        # import so a roster_limits bug can never break day advancement.
        try:
            import roster_limits as _rl
            blockers.extend(_rl.roster_limit_blockers(self))
        except Exception as _e:
            _fail_closed('roster_limits', _e)
        # Hard lineup eligibility: injured/IR dressed (L1/PP1) blocks
        # Continue -- a label on the card is not eligibility.
        try:
            _ut_ir = getattr(self, 'user_team', None) or (
                getattr(gm, 'user_team', None) if gm else None)
            if _ut_ir is not None:
                import ir_system as _irs_gate
                _bad = _irs_gate.ineligible_dressed(
                    getattr(_ut_ir, 'lineup', None) or {})
                if _bad:
                    _detail = "; ".join(
                        f"{getattr(pl, 'full_name', '?')} at "
                        f"{', '.join(slots)}" for pl, slots in _bad)
                    def _auto_scrub_lineup(_t=_ut_ir):
                        """Auto-fix: replace ineligible dressed slots with
                        best healthy scratches (scrub_team_lineup). Headless
                        sims have no Lines screen -- without this the day
                        soft-locks forever (R16b determinism boot)."""
                        from roster_limits import scrub_team_lineup
                        _lu, _fixed = scrub_team_lineup(_t)
                        return _fixed > 0
                    blockers.append({
                        'id': 'injured_dressed',
                        'title': 'Injured/IR player dressed',
                        'detail': (
                            f"{_detail}. Injured and IR/LTIR players "
                            "cannot be dressed — replace them in Lines "
                            "or activate them from IR first."),
                        'action_id': 'lines',
                        'action_label': 'Open Lines',
                        'auto_action': ('Auto-replace with healthy scratches',
                                        _auto_scrub_lineup),
                    })
        except Exception as _e:
            _fail_closed('injured_dressed', _e)
        # Item 7 follow-up: the human club must wear exactly 1 C + 2 As --
        # chosen by the user, never auto-repaired -- before the day can
        # advance. The action opens the mandatory picker directly.
        # Fantasy-draft deferral: after the draft, rosters are letter-less
        # by design until the first preseason game day arms the picker, so
        # the blocker stays suppressed for that window.
        try:
            if gm is not None and not gm._captaincy_blocker_suppressed():
                _ut = getattr(gm, 'user_team', None)
                if _ut is not None and (
                        getattr(gm, '_captaincy_choice_pending', False)
                        or gm._captaincy_needs_choice(_ut)):
                    if not gm._captaincy_mandatory_window_open(_ut):
                        # R1(a): season already underway -- the mandatory
                        # picker must never fire mid-season, so it can
                        # never block day advancement either. Repair
                        # quietly (idempotent) instead of appending a
                        # blocker.
                        try:
                            gm._ensure_captaincy(_ut)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        gm._captaincy_choice_pending = False
                    else:
                        def _auto_captains(_t=_ut, _app=self):
                            """Auto-resolve: pick C + 2 As by leadership/tenure."""
                            try:
                                from auto_resolve import auto_choose_captains
                                result, err = auto_choose_captains(_t)
                                if err:
                                    _app.add_news(
                                        f"Auto-captaincy failed: {err}")
                                    return
                                cap, alts = result
                                # Apply via player.captaincy ('C'/'A'/None),
                                # then clear any stale letters first.
                                try:
                                    for _p in (getattr(_t, 'roster', None)
                                               or []):
                                        if getattr(_p, 'captaincy', '') in (
                                                'C', 'A'):
                                            _p.captaincy = ''
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                                cap.captaincy = 'C'
                                for _a in alts:
                                    _a.captaincy = 'A'
                                try:
                                    gm._captaincy_choice_pending = False
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                                _names = ", ".join(
                                    getattr(p, 'full_name', '?')
                                    for p in alts)
                                _app.add_news(
                                    f"Auto-named captains: C "
                                    f"{getattr(cap, 'full_name', '?')}, As "
                                    f"{_names}.")
                            except Exception as e:
                                try:
                                    _app.add_news(
                                        f"Auto-captaincy failed: {e}")
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                        blockers.append({
                            'id': 'captaincy_choice',
                            'title': 'Name your captains',
                            'detail': ('NHL Rule 6.1: your club needs exactly one '
                                       'captain (C) and two alternates (A) before '
                                       'the season can continue.'),
                            'action': ('Choose Captains',
                                       lambda: gm._require_captaincy_choice(_ut)),
                            'auto_action': ('Auto-pick Captains', _auto_captains),
                        })
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Pre-season coach expectations meeting (Eastside-style, non-modal):
        # the user can navigate anywhere; only day-advance is gated until
        # the meeting is held. The blocker dict is built by
        # coach_season_meeting.season_meeting_blocker (None when nothing is
        # pending); _show_continue_blockers presents it automatically.
        try:
            from coach_season_meeting import season_meeting_blocker
            _sm_blocker = season_meeting_blocker(self)
            if _sm_blocker:
                blockers.append(_sm_blocker)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Item 7 workflow inbox: ONLY due inbox decisions stop Continue.
        # FYI mail (however urgent-flagged) and decisions with time left
        # never appear here. Headless sims skip the stop -- expiry sweeps
        # resolve undecided mail there, there is no GM to decide.
        try:
            if not getattr(self, '_headless_sim', False):
                import workflow_inbox as _wi
                _ut = getattr(self, 'user_team', None)
                _msgs = list(getattr(getattr(_ut, 'inbox', None),
                                     'messages', None) or [])
                _today = getattr(self, 'current_date', None)
                for _b in _wi.continue_blockers(_msgs, _today):
                    if not any(b.get('id') == _b['id'] for b in blockers):
                        blockers.append(_b)
        except Exception as _e:
            _fail_closed('inbox_decisions', _e)
        if blockers:
            _tlog('done_with_blockers')
            # Delegate to Assistant GM: every blocker that lacks an
            # auto_action gets its safe one (fantasy/entry draft, due
            # inbox decisions); non-delegatable stops stay bare and the
            # UI shows why. Same option headless sims auto-run.
            try:
                import assistant_gm_delegate as _agd
                _agd.attach_auto_actions(self, blockers)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return ("Continue", blockers)
        # SLATE GUARANTEE, Part 2 (2026-10-02): a short season slate is a
        # hard stop -- the season cannot advance into awards/playoffs with
        # missing games. Armed by _handle_slate_shortfall (GUI mode); no
        # user action can clear it -- the detail names the short clubs and
        # says to report it -- so there is deliberately no 'action' jump.
        # Dismissing the card never clears it: it persists until the data
        # is repaired.
        try:
            _sis = getattr(self, '_season_integrity_shortfall', None)
            if _sis:
                if isinstance(_sis, list):
                    _sis_det = "; ".join(
                        f"{_n} {_gp}/{_t} (short {_t - _gp})"
                        for _n, _gp, _t in _sis)
                else:
                    _sis_det = ("One or more clubs finished short of the "
                                "scheduled slate.")
                blockers.append({
                    'id': 'season_integrity',
                    'title': 'Season slate incomplete -- season halted',
                    'detail': ("The regular season ended with clubs short "
                               "of their scheduled games: "
                               f"{_sis_det}. This is a data-integrity stop, "
                               "not a task to complete -- report it so the "
                               "missing games can be investigated. The "
                               "season will not advance."),
                })
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Gating T2-Phase 2: the pending-items registry is the unified read
        # path. BLOCKS_ADVANCE and PAUSES_DAY entries gate the day exactly
        # like the hardcoded blockers above; RESUMABLE entries never block
        # (they surface via resume chips). No Tier-2 dialog may register a
        # BLOCKS_ADVANCE entry -- dialogs never block the day, their parent
        # flows might.
        try:
            _gpi = importlib.import_module("popup_system").get_pending_items
            _BA = importlib.import_module("popup_system").BLOCKS_ADVANCE
            _PD = importlib.import_module("popup_system").PAUSES_DAY
            for _it in _gpi(self, kinds=(_BA, _PD)):
                _iid = _it.get("id")
                if any(b.get("id") == _iid for b in blockers):
                    continue
                _screen = _it.get("screen_id")

                def _jump(_s=_screen):
                    try:
                        self.show_screen(_s)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # The question is waiting where it was left: re-present
                    # any unanswered card parked for that screen.
                    try:
                        represent_screen_questions = importlib.import_module("popup_system").represent_screen_questions
                        represent_screen_questions(self, _s, parent=self)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                blockers.append({
                    "id": _iid,
                    "title": _it.get("title", "Pending item"),
                    "detail": _it.get("detail", ""),
                    "action": ("Go to it", _jump),
                })
        except Exception as _e:
            _fail_closed('pending_items', _e)
        if blockers:
            try:
                import assistant_gm_delegate as _agd
                _agd.attach_auto_actions(self, blockers)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return ("Continue", blockers)
        # Trade deadline day: the day runs on a 30-minute game clock
        # (9:00 AM -> 3:00 PM ET). Each press advances the clock one
        # increment -- instant AI answers, league deals, countdown.
        try:
            if self.is_trade_deadline_day():
                from trade_deadline_manager import get_deadline_manager
                _mgr = get_deadline_manager(self.game_manager)
                if not _mgr.clock_active(self.current_date):
                    return ("Deadline Day", [])
                if not _mgr._clock_store().get('expired'):
                    return (f"+30m ({_mgr.clock_display()})", [])
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Game-day label: pressing it opens the game-day inbox bundle
        # (presser + team talk + Watch/Quick choice) instead of simming.
        try:
            if (self._career_prompts_allowed()
                    and not getattr(self, '_game_day_resolution', None)
                    and self._is_user_game_day()):
                return ("Game Day", [])
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return ("Next Day", [])

    def handle_elc_offer(self, player, salary, signing_bonus=0,
                         performance_bonus=0, team=None):
        """Negotiated ELC signing with an unsigned rights-held prospect.

        Validates the ELC band (base inside [floor, ceiling], signing
        bonus <= 10% of base, performance bonus <= $1M/yr), runs the
        prospect handshake (accept / counter / reject), and on acceptance
        finalizes through the league's canonical ELC path: contract with
        bonuses, rights consumed, assigned to junior/AHL by eligibility.

        Returns {verdict, counter, note}. "counter" carries the agent's
        number for one-click acceptance in the view.
        """
        import salary_cap_system as _scs
        league = getattr(self, 'league', None)
        # MP: the host passes the acting manager's team; single-player and
        # the host's own UI leave it None and use user_team as before.
        if team is None:
            team = getattr(self, 'user_team', None)
        try:
            season = getattr(league, 'season_year', None)
        except Exception:
            season = None
        # Guard: only the user's unsigned rights-held prospect.
        try:
            _own = (getattr(player, 'contract', None) is None
                    and (getattr(player, 'rights_team', '') or '')
                    == getattr(team, 'team_name', ''))
        except Exception:
            _own = False
        if not _own or league is None or team is None:
            return {"verdict": "invalid", "counter": None,
                    "note": "He isn't your unsigned prospect."}
        try:
            age = int(getattr(player, 'age', 20) or 20)
        except Exception:
            age = 20
        # CBA 9.2: ELC term and eligibility use the player's age on
        # September 15 of the signing year, not his current age.
        try:
            _s15 = _age_on_sept15(getattr(player, 'birth_date', ''), season)
        except Exception:
            _s15 = None
        _elc_age = _s15 if _s15 is not None else age
        floor, ceil, years = _scs.elc_band(_elc_age, season)
        if years <= 0:
            return {"verdict": "invalid", "counter": None,
                    "note": ("He isn't ELC-eligible: at 25+, the Entry "
                             "Level System no longer applies (new CBA -- "
                             "the old European 25-27 exception is gone). "
                             "Sign him to a standard contract instead.")}
        try:
            salary = int(salary)
            signing_bonus = int(signing_bonus or 0)
            performance_bonus = int(performance_bonus or 0)
        except Exception:
            return {"verdict": "invalid", "counter": None,
                    "note": "Bonuses must be numbers."}
        max_signing = int(round(salary * _scs.ELC_SIGNING_BONUS_PCT))
        if not (floor <= salary <= ceil):
            return {"verdict": "invalid", "counter": None,
                    "note": (f"ELC base must sit inside the band "
                             f"${floor:,} - ${ceil:,}/yr.")}
        if not (0 <= signing_bonus <= max_signing):
            return {"verdict": "invalid", "counter": None,
                    "note": (f"Signing bonus is capped at 10% of base "
                             f"(${max_signing:,}/yr).")}
        if not (0 <= performance_bonus <= _scs.ELC_PERF_BONUS_MAX):
            return {"verdict": "invalid", "counter": None,
                    "note": (f"Performance bonus is capped at "
                             f"${_scs.ELC_PERF_BONUS_MAX:,}/yr.")}
        # 9.3(a): base salary + signing bonus (+ games-played bonuses,
        # not modeled) may not exceed the max annual compensation.
        # Schedule-A performance bonuses are capped separately.
        if salary + signing_bonus > _scs.elc_max_annual_comp(season):
            return {"verdict": "invalid", "counter": None,
                    "note": (f"Base + signing bonus may not exceed the ELC "
                             f"max of "
                             f"${_scs.elc_max_annual_comp(season):,}/yr.")}
        ask = _scs.elc_prospect_ask(player, season)
        res = _scs.elc_handshake(ask, salary, signing_bonus,
                                 performance_bonus)
        if res["verdict"] != "accepted":
            return res
        try:
            ok = bool(league.finalize_elc_signing(
                team, player, salary, years, signing_bonus,
                performance_bonus))
        except Exception:
            ok = False
        if not ok:
            return {"verdict": "invalid", "counter": None,
                    "note": "The signing couldn't be completed."}
        try:
            self.add_news(
                f"{player.full_name} signs an entry-level contract with "
                f"{getattr(team, 'team_name', 'the club')} "
                f"(${salary:,}/yr x {years} yrs, ${signing_bonus:,} signing "
                f"bonus, ${performance_bonus:,}/yr in performance bonuses).")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            self.update_all_views()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return {"verdict": "accepted", "counter": None,
                "note": (f"Signed: ${salary:,}/yr x {years} yrs "
                         f"(+${signing_bonus:,} SB, "
                         f"+${performance_bonus:,}/yr perf). He'll report to "
                         f"{getattr(player, 'playing_where', 'the minors')}.")}

    def open_fantasy_draft_window(self):
        """Open the Fantasy Draft window. UI-agnostic: routes via _ui_notify."""
        self._ui_notify("open_fantasy_draft")

    def open_trade_window(self):
        """Open the Trade Center. UI-agnostic: routes via _ui_notify.

        These methods lived on HockeyManagerGUI (Tkinter) and were never
        ported to GameManager -- blocker dicts referenced them via
        ``self.open_trade_window`` and raised AttributeError at dict
        construction time, which get_continue_state's broad
        ``except Exception: pass`` then swallowed, silently dropping the
        salary cap/floor blockers. Native UI blockers should prefer the
        UI-agnostic 'action_id'/'action_label' dict format; these methods
        exist so any direct reference (legacy tuple callables, UI
        subclasses, QA harnesses) resolves safely.
        """
        self._ui_notify("open_trade_window")

    def open_free_agency_window(self):
        """Open Free Agency. UI-agnostic: routes via _ui_notify.

        See open_trade_window -- same never-ported Tkinter method story.
        """
        self._ui_notify("open_free_agency_window")

    def process_trade_block_offers(self):
        """Process trade offers for players on the trade block."""
        if not self.trade_block:
            return  # No players on trade block
            
        # Trade offer tracking
        offers_received = []
        
        # For each player on the trade block
        for player in self.trade_block:
            # Belief production + pricing are per-perceiver (pass 4):
            # each interested club files its pro-scout belief on the
            # listed player and prices him through its own eye.  The
            # old single true-OVR base value priced him identically --
            # and exactly -- for all 31 rivals.
            trade_block_discount = 0.85  # 15% discount
            _season = getattr(getattr(self, 'league', None),
                              'season_year', None)
            
            # Get teams potentially interested in the player
            interested_teams = []
            for team in self.league.teams:
                if team == self.user_team:
                    continue
                try:
                    from scouting_profiles import ensure_ai_beliefs
                    ensure_ai_beliefs([team], [player], kind="pro",
                                      season=_season)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

                # Check if team needs this position
                pos_count = sum(1 for p in team.roster if p.primary_position == player.primary_position)
                pos_need = pos_count < 3
                
                # Check cap space
                try:
                    from salary_cap_system import cap_headroom as _chr_tb, player_aav as _paav_tb
                    has_cap_space = _chr_tb(team) >= _paav_tb(player)
                except Exception:
                    has_cap_space = False
                
                # Check if team is looking to improve (based on standings)
                team_stats = self.league.standings.get(team.team_name, {'Points': 0})
                try:
                    team_rank = sorted(self.league.standings.values(), 
                                     key=lambda x: x['Points'], 
                                     reverse=True).index(team_stats)
                    is_improving = team_rank > 16  # Bottom half of the league
                except ValueError:
                    is_improving = True  # Default to improving if team not found in standings
                
                # Calculate interest factor based on team needs
                interest_level = 0
                
                if pos_need:
                    interest_level += 30
                    
                if has_cap_space:
                    interest_level += 20
                    
                if is_improving:
                    interest_level += 20
                    
                # Adjust based on player quality relative to team:
                # own roster exact by design; the listed player through
                # this club's belief eye, never sealed truth.
                try:
                    from scouting_profiles import belief_overall
                    # Own roster through the same registry: exact by
                    # design, and zero sealed reads in this function.
                    team_avg_ovr = (sum(
                        float(belief_overall(p, team=team))
                        for p in team.roster) / len(team.roster)
                        if team.roster else 70)
                    _player_belief = float(belief_overall(player,
                                                          team=team))
                except Exception:
                    _player_belief = 70.0
                if _player_belief > team_avg_ovr + 5:
                    interest_level += 30
                    
                # Positional need based on team composition
                if player.primary_position == PlayerPosition.GOALIE and pos_count == 0:
                    interest_level += 50  # Teams desperately need goalies
                
                # Teams more interested in younger players with potential
                # (this club's filed belief grade, A/B family).
                try:
                    from scouting_profiles import perceived_potential_grade
                    _belief_grade = perceived_potential_grade(player,
                                                              team=team)
                except Exception:
                    _belief_grade = ""
                if player.age < 25 and _belief_grade[:1] in ('A', 'B'):
                    interest_level += 25
                
                # Track interested teams with their interest level
                if interest_level >= 50 and has_cap_space:  # Only consider teams with significant interest
                    interested_teams.append((team, interest_level))
            
            # Sort teams by interest level
            interested_teams.sort(key=lambda x: x[1], reverse=True)
            
            # Have interested teams make offers
            for team, interest_level in interested_teams[:3]:  # Top 3 interested teams
                # Generate an offer based on interest level
                willingness_to_pay = 1.0 + (interest_level - 50) / 100  # 1.0 to 1.5 based on interest
                discounted_value = int(
                    self.calculate_player_value(player,
                                                perceiver_team=team)
                    * trade_block_discount)
                offer_value = int(discounted_value * willingness_to_pay)
                
                # Prepare trade package
                trade_package = self.generate_trade_package(team, player, offer_value)
                
                if trade_package:
                    offers_received.append({
                        'team': team,
                        'player_wanted': player,
                        'offer': trade_package,
                        'interest_level': interest_level
                    })
        
        # If offers were received, present them to the user
        if offers_received:
            self.present_trade_offers(offers_received)

    def send_email_to_user(self, message):
        """Send an email message to the user's inbox. Loud on failure:
        a swallowed email is a lost blocker/decision."""
        team = getattr(self, 'user_team', None)
        inbox = getattr(team, 'inbox', None)
        if inbox is None:
            print(f"WARNING: email dropped, no user inbox: "
                  f"{getattr(message, 'subject', message)!r}")
            return False
        # Item 7: stamp the game-calendar deadline centrally so every
        # producer's decision mail counts down in the workflow inbox.
        try:
            import workflow_inbox as _wi
            _wi.stamp_message(message, getattr(self, 'current_date', None))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        inbox.add_message(message)
        try:
            self.update_inbox_notification()
        except Exception as _e:
            print(f"inbox notification update failed: {_e}")
        return True

    def send_email_to_team(self, team, message):
        """Deliver to a specific club's inbox (MP per-team flows).

        GameManager previously lacked this, so RFA/staff producers fell
        back to the host user's inbox even for other clubs. Stamps the
        workflow deadline like send_email_to_user."""
        inbox = getattr(team, 'inbox', None)
        if inbox is None:
            return False
        try:
            import workflow_inbox as _wi
            _wi.stamp_message(message, getattr(self, 'current_date', None))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        inbox.add_message(message)
        if team is getattr(self, 'user_team', None):
            try:
                self.update_inbox_notification()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return True

    def _sim_early_return(self, reason):
        """Headless diagnostics: name which simulate_day() early-return fired.

        Every early return in simulate_day() logs through here so a frozen
        date always leaves a trace naming the cause instead of failing
        silently. Uses debug_print (game_classes), never raises.
        """
        try:
            debug_print(f"[simulate_day] early-return: {reason} "
                        f"(date={getattr(self, 'current_date', '?')})")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def simulate_day(self):
        """Advance + post-advance wiring that must run even when a
        blocker parks the day (daily maintenance may not be reached):
        pipeline tick (idempotent per date), revolutionary/history
        ensure, invariant gate, game-day autosave. All loud, none
        raise into GUI."""
        _date_before = getattr(self, 'current_date', None)
        # Stamp the advancing thread so save/load from another thread
        # (UI after X-closing the progress dialog) refuse instead of
        # serializing/swapping half-advanced state. Re-entrant bulk
        # sims nest on the same thread: count, don't clear early.
        import threading as _threading_adv
        _prev_adv_tid = getattr(self, '_advance_thread_id', None)
        self._advance_thread_id = _threading_adv.get_ident()
        try:
            result = self._simulate_day_impl()
        except Exception:
            self._advance_thread_id = _prev_adv_tid
            raise
        try:
            import revolutionary_systems as _rev
            _rev.ensure_state(getattr(self, 'league', None))
            _rep = _rev.pipeline_advance_day(
                getattr(self, 'league', None),
                getattr(self, 'current_date', None), app=self)
            if isinstance(_rep, dict) and _rep.get("skipped") == "error":
                print(f"pipeline daily tick error: {_rep.get('error')}")
        except Exception as _pe:
            print(f"pipeline daily tick failed: {_pe}")
        try:
            if getattr(self, 'league_history', None) is None:
                from league_history import LeagueHistory
                self.league_history = LeagueHistory()
        except Exception as _he:
            print(f"league history ensure failed: {_he}")
        try:
            from invariant_checker import check_league as _chk
            _m = getattr(getattr(self, 'current_date', None), 'month', 10)
            _phase = ('offseason' if _m in (6, 7, 8)
                      else 'preseason' if _m == 9 else 'regular')
            _res = _chk(getattr(self, 'league', None),
                        on_date=getattr(self, 'current_date', None),
                        phase=_phase)
            # End-of-day compliance timing: pipeline tick + trades run
            # AFTER the last daily_compliance, so a merit swap/senddown
            # could leave a club under_floor / dress-short / AHL-over
            # at the nightly check with nobody left to fix it that day.
            # Only on fixable errors (rare): one more compliance pass,
            # then re-check. Human club stays human (daily_compliance
            # skips it) unless bulk-simming, where it is AI-run.
            _fixable = {"under_floor", "dress_short_uncoverable",
                        "ahl_over_hard", "active_roster_over",
                        "duplicate_player", "cap_over"}  # S2: cap_over
            # was excluded, so small post-compliance overages (trade/
            # signing inflow after daily_compliance) persisted nightly
            if any(_v.get('severity') == 'error'
                   and _v.get('code') in _fixable
                   for _v in _res.get('violations', [])):
                try:
                    _ut = getattr(self, 'user_team', None)
                    _armed = False
                    if _ut is not None and getattr(
                            self, '_bulk_simming', False) and not getattr(
                            _ut, '_bulk_ai_run', False):
                        _ut._bulk_ai_run = True
                        _armed = True
                    try:
                        _nhl = [t for t in (
                            getattr(getattr(self, 'league', None),
                                    'teams', None) or [])
                            if getattr(t, 'league_name',
                                       'National Hockey League')
                            == 'National Hockey League']
                        _aim = getattr(self, 'ai_manager', None)
                        if _aim is not None:
                            try:
                                _aim._league_ref = getattr(
                                    self, 'league', None)
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                            _aim.daily_compliance(
                                _nhl,
                                getattr(getattr(self, 'league', None),
                                        'free_agents', []),
                                getattr(self, 'current_date', None))
                    finally:
                        if _armed:
                            _ut._bulk_ai_run = False
                    _res = _chk(getattr(self, 'league', None),
                                on_date=getattr(
                                    self, 'current_date', None),
                                phase=_phase)
                except Exception as _ce:
                    print(f"end-of-day compliance failed: {_ce}")
            # Offseason: dress/floor findings are phase-soft WARNs,
            # so the error-triggered daily_compliance above never
            # fires in June-August -- and daily_compliance must not
            # run on Jul 1 anyway (its floor/depth signings preempt
            # the human GM's market). But the pipeline tick above
            # runs AFTER rollover_roster_fill: its callups supersede
            # emergency fillers (filler_unneeded) and merit-swap
            # demotions strand lineup slots (lineup_not_on_roster /
            # dress_short), with nobody left to repair them that
            # day (v92 rollover 16/47 warnings vs prior 0/4). Run
            # the no-market-signing repair sweep instead, then
            # re-check. under_floor is deliberately not repaired:
            # PD-21 market-first, Jul 15 hard heal by design.
            _repair_codes = {"dress_short_uncoverable",
                             "dress_short_recallable",
                             "filler_unneeded",
                             "lineup_not_on_roster", "fa_pool_over"}
            if _phase == 'offseason' and any(
                    _v.get('code') in _repair_codes
                    for _v in _res.get('violations', [])):
                try:
                    _nhl = [t for t in (
                        getattr(getattr(self, 'league', None),
                                'teams', None) or [])
                        if getattr(t, 'league_name',
                                   'National Hockey League')
                        == 'National Hockey League']
                    _aim = getattr(self, 'ai_manager', None)
                    if _aim is not None and hasattr(
                            _aim, 'offseason_roster_repair'):
                        _aim.offseason_roster_repair(
                            _nhl, getattr(self, 'league', None),
                            getattr(self, 'current_date', None))
                        _res = _chk(
                            getattr(self, 'league', None),
                            on_date=getattr(
                                self, 'current_date', None),
                            phase=_phase)
                except Exception as _ce:
                    print(f"offseason roster repair failed: {_ce}")
            self._last_invariant_result = _res
            for _v in (_res.get('violations', [])
                       if isinstance(_res, dict) else []):
                if _v.get('severity') == 'error':
                    print(f"INVARIANT ERROR {_v.get('team')} "
                          f"{_v.get('code')}: {_v.get('detail')}")
        except Exception as _ie:
            print(f"invariant check failed: {_ie}")
        # Game-day autosave hook (fix2 lane B): only when the date
        # actually advanced (blocker/MP-vote early returns don't
        # save), never mid bulk-sim (catches up on the first normal
        # advance after; last-game-date is not stamped while paused).
        try:
            _date_after = getattr(self, 'current_date', None)
            _norm = lambda _d: _d.date() if hasattr(_d, 'hour') else _d
            if (_date_before is not None and _date_after is not None
                    and _norm(_date_after) > _norm(_date_before)
                    and not getattr(self, '_bulk_simming', False)):
                _sm = getattr(self, 'save_manager', None)
                if _sm is not None:
                    _sm.autosave_game_day(_date_after)
        except Exception as _ae:
            print(f"game-day autosave hook failed: {_ae}")
        self._advance_thread_id = _prev_adv_tid
        return result

    def _simulate_day_impl(self):
        """Completely reworked daily simulation that properly handles all scenarios"""
        # MULTIPLAYER (Phase 2) advance gate: in host mode the day advances
        # ONLY through the EHM ready gate (_mp_fire_authorized_advance sets
        # _mp_advance_authorized). Any other path into here becomes a ready
        # vote instead. Clients never advance -- they vote via Ready.
        if getattr(self, 'mp_host', None) is not None \
                and not getattr(self, '_mp_advance_authorized', False):
            self._mp_toggle_host_ready()
            self._sim_early_return("mp-host-not-authorized: converted to ready vote")
            return
        if getattr(self, 'mp_client', None) is not None \
                and getattr(self, 'mp_host', None) is None:
            self._mp_toast("Only the host advances days -- "
                           "use Ready to vote for the advance.")
            self._sim_early_return("mp-client: only host advances")
            return
        # BLOCKERS FIRST: pressing tasks (e.g. an active fantasy draft) must
        # be completed before the day advances. Show what is blocking and
        # offer a jump to it -- never silently do nothing.
        _label, blockers = self.get_continue_state()
        if blockers and getattr(self, '_headless_sim', False):
            # Headless sims have no UI to clear blockers: run each
            # blocker's auto_action (real logic, never a no-op) and re-check.
            # Bounded rounds -- a blocker with no working auto_action still
            # stops the day instead of looping forever.
            blockers = self._headless_auto_resolve_blockers(blockers)
        if blockers:
            # A blocker that appeared after the host readied must rescind
            # the vote -- the day can't advance like this.
            if getattr(self, '_mp_host_ready', False):
                self._mp_host_ready = False
                try:
                    _payload = self.mp_host.broadcast_advance_status(False)
                except Exception:
                    _payload = None
                self._mp_refresh_continue_ui(_payload)
            self._show_continue_blockers(blockers)
            try:
                _bids = [str((b or {}).get('id', '?')) for b in (blockers or [])]
            except Exception:
                _bids = ['?']
            self._sim_early_return(f"blockers-present: {','.join(_bids)}")
            return

        # Prevent double-clicks: the dashboard helper also paints
        # "Processing..." BEFORE the heavy work starts.
        dashboard = getattr(self, 'dashboard', None)
        if (dashboard is not None
                and getattr(getattr(dashboard, 'continue_btn', None), '_enabled', True) is False):
            self._sim_early_return("already-processing: continue button disabled")
            return  # Already processing, ignore this click
        self._set_continue_feedback(True, "Starting simulation...")

        # TRADE DEADLINE DAY: the day runs on a 30-minute game clock
        # (9:00 AM -> 3:00 PM ET) instead of a full-day sim. Each press of
        # Continue advances the clock one increment: AI GMs answer trade
        # talks instantly, league deals break, and the countdown ticks
        # toward the 3 PM close. When the clock expires the day finishes
        # normally (games sim, date advances).
        if self._maybe_run_deadline_clock_tick():
            self._set_continue_feedback(False)
            # MP: a clock tick IS the gated advance for deadline day -- sync
            # the clients (trades break on ticks). Ready-cycle reset happens
            # in _mp_fire_authorized_advance's finally block.
            if getattr(self, 'mp_host', None) is not None \
                    and getattr(self, '_mp_advance_authorized', False):
                self._mp_after_deadline_tick()
            self._sim_early_return("deadline-clock-tick: 30-min increment, date held")
            return

        # Resuming after the game-day inbox bundle: daily maintenance
        # (scout report, career daily, ...) already ran before the bundle
        # opened, so skip it -- the day must not double-process.
        _resuming_after_bundle = bool(getattr(self, '_continue_after_bundle', False))
        if _resuming_after_bundle:
            self._continue_after_bundle = False

        try:
            # PLAYOFF PHASE (date-driven): once the bracket is alive, the
            # date keeps advancing -- each Next Day sims that day's
            # scheduled playoff games through the bracket. Bracket
            # controls keep working: either path driving first wins
            # (exactly-once is enforced in try_play_scheduled_game).
            if self._playoffs_in_progress():
                self._simulate_playoff_day()
                self._sim_early_return("playoff-day: bracket path advanced the date")
                return

            # Check for season end by games completed (primary trigger).
            # The date cutoff is only a safety net set AFTER the last scheduled
            # game, since the generated schedule can run past April 15.
            season_complete = self._check_season_complete()

            if season_complete:
                self.end_of_season()
                self._set_continue_feedback(False)
                self._sim_early_return("season-complete: end_of_season ran")
                return

            last_game_date = getattr(self, '_season_last_game_date', None)
            if last_game_date is None:
                try:
                    game_dates = [e.get('date') for e in self.league.schedule
                                  if isinstance(e, dict) and e.get('date')]
                    if game_dates:
                        last_game_date = max(game_dates)
                except Exception:
                    last_game_date = None
                self._season_last_game_date = last_game_date
            if last_game_date and self.current_date > last_game_date + timedelta(days=7):
                self.end_of_season()
                self._set_continue_feedback(False)
                self._sim_early_return("past-last-game-plus-7: end_of_season ran")
                return

            # Process daily maintenance tasks FIRST (before checking games)
            if not _resuming_after_bundle:
                self._set_continue_feedback(True, "Processing daily tasks...")
                self._process_daily_maintenance()
            
            # Get today's games - OPTIMIZED with early break and caching
            todays_games = []
            
            # Use cached result if available (cache for current date)
            cache_key = f"games_{self.current_date.isoformat()}"
            if hasattr(self, '_schedule_cache') and cache_key in self._schedule_cache:
                todays_games = self._schedule_cache[cache_key]
            else:
                # Create cache if it doesn't exist
                if not hasattr(self, '_schedule_cache'):
                    self._schedule_cache = {}
                
                # Process schedule with early termination
                games_found = 0
                max_games_per_day = 16  # NHL typically has max 16 games per day
                
                for item in self.league.schedule:
                    # Early termination if we found enough games or past today's date
                    if games_found >= max_games_per_day:
                        break
                        
                    try:
                        # Handle tuple format: (date, home_team, away_team) or (date, event_type, event_data)
                        if isinstance(item, tuple) and len(item) >= 2:
                            item_date = item[0]
                            # Skip if date is past today (schedule is sorted)
                            if hasattr(item_date, 'year') and item_date > self.current_date:
                                break
                            # Process if date matches today
                            if item_date == self.current_date:
                                # Only add if it's a game (not an NHL event)
                                if len(item) >= 3 and item[1] != 'NHL_EVENT':
                                    # Convert tuple to standardized dictionary format
                                    game_dict = {
                                        'date': item[0],
                                        'home_team': item[1],
                                        'away_team': item[2],
                                        'event_type': 'GAME'
                                    }
                                    todays_games.append(game_dict)
                                    games_found += 1
                        # Handle dictionary format
                        elif isinstance(item, dict):
                            item_date = item.get('date')
                            # Skip if date is past today
                            if item_date and item_date > self.current_date:
                                break
                            # AHL (and any non-NHL league) games live on the
                            # same schedule list but are NEVER day-simmed --
                            # the minors get a lightweight generated ledger
                            # (ahl_system), not game sims. Letting them into
                            # todays_games burned the 16-game daily budget and
                            # silently dropped real NHL games from the sim.
                            if item.get('league', 'NHL') != 'NHL':
                                continue
                            # Playoff games live on the schedule for display
                            # but are simmed through the playoff bracket --
                            # never double-sim them here.
                            if item.get('playoff'):
                                continue
                            # Process if date matches today
                            if item_date == self.current_date and item.get('event_type') != 'NHL_EVENT':
                                todays_games.append(item)
                                games_found += 1
                    except (AttributeError, TypeError, IndexError) as e:
                        # Skip malformed schedule items
                        continue
                
                # Cache the result for potential future use
                self._schedule_cache[cache_key] = todays_games
                
                # Clean old cache entries to prevent memory bloat
                if len(self._schedule_cache) > 7:  # Keep only last week
                    oldest_key = min(self._schedule_cache.keys())
                    del self._schedule_cache[oldest_key]
            
            # Game-day inbox bundle: pre-match presser + team talk +
            # Watch/Quick choice as one interactive inbox message instead
            # of modals. When it opens, the day waits for the user's pick.
            # Preseason exhibitions skip the bundle -- they're quick-simmed
            # quietly, like the real league treats September hockey.
            _all_preseason = bool(todays_games) and all(
                isinstance(g, dict) and g.get('preseason')
                for g in todays_games)
            if (not _resuming_after_bundle and not _all_preseason
                    and self._maybe_open_game_day_bundle(todays_games)):
                # Bundle opened: the day waits for the user's Watch/Quick
                # pick. Dismiss the loading overlay so they can interact.
                self._set_continue_feedback(False)
                self._sim_early_return("game-day-bundle: waiting for user Watch/Quick pick")
                return

            # NHL Rule 6.1: every club must have 1C+2As before opening night.
            # Runs once per phase -- at the first preseason game day AND the
            # first regular-season game day. Preseason: AI clubs auto-repair,
            # human club gets a non-blocking reminder. Regular season: the
            # mandatory picker blocks the human GM until captains are named.
            # A valid existing captain is never overwritten.
            if todays_games:
                _sy = getattr(getattr(self, 'league', None), 'season_year', None)
                _phase = "preseason" if _all_preseason else "regular"
                if (_sy is not None
                        and getattr(self, '_captaincy_checked_phase', None)
                        != (_sy, _phase)):
                    self._captaincy_checked_phase = (_sy, _phase)
                    _ut = getattr(self, 'user_team', None)
                    # Fantasy-draft deferral ends here: the first game day
                    # of preseason (or the regular season, if preseason was
                    # skipped) is when captains get set.
                    try:
                        _dgm = getattr(self, 'game_manager', None)
                        if _dgm is not None:
                            _dgm._fantasy_draft_captaincy_deferred = False
                            # Tell the captaincy check which phase we're in
                            # so it knows whether to remind or block.
                            _dgm._captaincy_check_phase = _phase
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # NOTE (Item 7): the captaincy helpers live on
                    # GameManager, but this is a HockeyManagerGUI method --
                    # the old self._ensure_captaincy call here was dead
                    # (AttributeError, swallowed by the except below), so
                    # the opening-night check never ran. Route via the
                    # game manager to make both paths live.
                    _gm = getattr(self, 'game_manager', None)
                    for _t in (getattr(getattr(self, 'league', None),
                                       'teams', None) or []):
                        try:
                            if _gm is not None:
                                _nc = _gm._opening_night_captaincy_check(
                                    _t, _ut)
                            else:
                                _nc = None
                            if _nc and _t is _ut:
                                self.add_news(
                                    f"© {_nc} has been named captain of the "
                                    f"{getattr(_t, 'team_name', 'club')}.")
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # Preseason reminder: if the human club still needs
                    # captains, post a non-blocking inbox task. The
                    # regular-season phase will enforce it with the picker.
                    # Preseason reminder with visible timeline: the user sees
                    # exactly how long they have before the picker blocks
                    # at opening night.
                    try:
                        if (_phase == "preseason" and _gm is not None
                                and getattr(_gm, "_captaincy_choice_pending",
                                            False)):
                            _days, _ddl = _gm.get_captaincy_deadline_info()
                            if _days is not None and _ddl is not None:
                                _when = (f"Opening night is in {_days} day"
                                         f"{'s' if _days != 1 else ''} "
                                         f"({_ddl.strftime('%b %d')})")
                            else:
                                _when = "before opening night"
                            self.add_news(
                                f"Ⓒ Preseason tasks: name your captain (C) and "
                                f"two alternates (A) {_when}. "
                                f"Open the roster to choose -- the picker "
                                f"will block you at opening night if "
                                f"it's still not done. You can also assign "
                                f"jersey numbers from the roster.")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # Numbers finalized with the captaincy: freed favorites
                    # get claimed unless the player started a legacy with
                    # his current number. Old saves backfill retired
                    # numbers first so nothing legal gets repaired away.
                    try:
                        import immortality as _im2
                        for _t in (getattr(getattr(self, 'league', None),
                                           'teams', None) or []):
                            try:
                                if (getattr(_t, 'league_name', '')
                                        != "National Hockey League"):
                                    continue
                                _im2.seed_retired_numbers(_t)
                                for _sw in _im2.finalize_team_numbers(_t, _sy):
                                    if _t is _ut and _sw.get("reason") == "favorite":
                                        _p = _sw.get("player")
                                        self.add_news(
                                            f"{getattr(_p, 'full_name', 'A player')} "
                                            f"switches from No. {_sw.get('old')} to "
                                            f"No. {_sw.get('new')} -- his favorite "
                                            f"number freed up.")
                            except Exception:
                                continue
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

            # D5 follow-up: undecided staff renewal offers lapse at the
            # first game day of the season (preseason or regular) -- the
            # staffer walks to the free-agent pool. Once per season.
            try:
                _rsy = getattr(getattr(self, 'league', None),
                               'season_year', None)
                if (_rsy is not None
                        and getattr(self, '_renewals_resolved_year', None)
                        != _rsy):
                    self._renewals_resolved_year = _rsy
                    import staff_renewals as _srr
                    for _rl in (_srr.resolve_pending_renewals(
                            self.league) or []):
                        try:
                            self.add_news("🧑‍💼 " + str(_rl))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            self._set_continue_feedback(True, "Simulating games...")
            # Process games if any exist
            if todays_games:
                # Rosters/tactics can change daily (trades, injuries, user tweaks):
                # drop the cached team-strength values so sims stay current.
                if hasattr(self, '_strength_cache'):
                    self._strength_cache.clear()
                # Milestone watches: one scan per day, pre-game presentation.
                # Preseason exhibitions don't count toward career milestones.
                self._milestone_pregame(
                    [g for g in todays_games
                     if not (isinstance(g, dict) and g.get('preseason'))])
                # Narrative ignition: rivalry pregame hype for user games.
                self._rivalry_pregame(
                    [g for g in todays_games
                     if not (isinstance(g, dict) and g.get('preseason'))])
                self._process_todays_games(todays_games)
                if getattr(self, '_abort_day_sim', False):
                    # Mid-team-talk save/load orphaned this day sim (the
                    # pre-load frame's objects are dead). Bail before
                    # post-day processing; the parked talk resumes from
                    # its session on the next Continue. The finally below
                    # still restores the Continue button.
                    self._abort_day_sim = False
                    self._sim_early_return("abort-day-sim: mid-team-talk save/load orphan")
                    return
            
            self._set_continue_feedback(True, "Updating injuries...")
            # Process injury recovery: countdown runs in GAMES MISSED, so only
            # teams that played today tick down (and today's new injuries
            # start counting with the next game).
            teams_played = set()
            for game in todays_games:
                try:
                    if isinstance(game, dict):
                        teams_played.add(game.get('home_team'))
                        teams_played.add(game.get('away_team'))
                    else:
                        teams_played.add(game[1])
                        teams_played.add(game[2])
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            teams_played.discard(None)
            self.game_manager._process_injury_recovery(teams_played or None)
            self.game_manager._process_suspension_service(teams_played or None)
            
            self._set_continue_feedback(True, "Processing AI decisions...")
            # Process AI team decisions (trades, signings, etc.)
            # Only every 7 days (handled internally by ai_manager)
            try:
                if hasattr(self.league, 'free_agents'):
                    free_agents = self.league.free_agents
                else:
                    free_agents = []
                # Only run AI for NHL teams -- minor league teams don't need
                # trade/FA/contract AI. This cuts 60 teams -> 32 (Small).
                nhl_teams = [t for t in self.league.teams
                             if getattr(t, 'league_name', 'National Hockey League') == 'National Hockey League']
                try:
                    self.game_manager.ai_manager.daily_compliance(
                        nhl_teams, free_agents, self.current_date)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                decisions = self.game_manager.ai_manager.process_daily_decisions(
                    nhl_teams, free_agents, self.current_date
                )
                # Log significant decisions
                for d in decisions[:5]:  # Limit spam
                    if hasattr(d, 'description'):
                        print(f"🤖 AI: {d.description}")
            except Exception as e:
                # Don't crash the game if AI fails
                print(f"AI manager error (non-fatal): {e}")
            # AI trade market (trade_market.py, additive): year-round
            # listings, bidding rounds, request shopping, trade blocks,
            # shortlist nudges. Never raises; cheap no-op when idle.
            try:
                import trade_market
                trade_market.process_market(
                    self, getattr(self, "league", None), self.current_date)
            except Exception as e:
                print(f"Trade market error (non-fatal): {e}")
            try:  # second compliance pass after market (Dec24)
                _nhl2 = [t for t in self.league.teams
                         if getattr(t, 'league_name', 'National Hockey League')
                         == 'National Hockey League']
                self.game_manager.ai_manager.daily_compliance(
                    _nhl2, getattr(self.league, 'free_agents', []),
                    self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # AI signings write their own headlines (signings,
            # market-setters, contract fallout) -- flush them into the
            # news feed with today's date.
            try:
                _ai_mgr = getattr(getattr(self, "game_manager", None),
                                  "ai_manager", None)
                _drain = getattr(_ai_mgr, "drain_pending_news", None)
                if callable(_drain):
                    for _story in _drain():
                        self.news_log.append({'date': self.current_date,
                                              'story': _story})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            
            # ALWAYS advance date and update UI (whether games existed or not)
            # Milestones hit today: ledger + four-viewpoint headlines, once
            # the day's career totals are final.
            self._milestone_postgame()
            self.current_date += timedelta(days=1)

            # Offseason programs weekly tick (offseason_programs.py): during
            # July + August, run one PracticeEngine tick per week for every
            # player with an assigned summer program. Ported from mainline.
            try:
                import offseason_programs as _osp
                if _osp.is_offseason(self.current_date) and \
                        self.current_date.weekday() == 0:  # Monday
                    _all_p = []
                    for _t in (getattr(getattr(self, "league", None),
                                       "teams", None) or []):
                        _all_p.extend(getattr(_t, "roster", None) or [])
                    _osp.run_offseason_week(_all_p,
                                            on_date=self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Pre-season coach expectations meeting: training camp opens
            # every September 1. The user club arms its season meeting;
            # every AI club resolves immediately. Season-idempotent (the
            # arm/resolve functions no-op when this season is done) and
            # never raises -- the meeting itself gates the NEXT advance
            # via the get_continue_state blocker, not this hook.
            try:
                if self.current_date.month == 9 and self.current_date.day == 1:
                    from coach_season_meeting import on_training_camp
                    on_training_camp(getattr(self, "game_manager", None) or self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Quarterly coach check-ins: after games ~20/40/60 the GM's
            # club arms a RESUMABLE check-in conversation (never blocks
            # the day; expires when the next quarter arms). AI clubs
            # resolve immediately -- no UI, never skipped. Season- and
            # mandate-idempotent, and never raises.
            try:
                from coach_checkins import on_day_advanced
                on_day_advanced(getattr(self, "game_manager", None) or self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Offer-sheet match windows: a sheet whose 7-day clock ran out
            # unanswered resolves as a decline -- the player goes to the
            # offering club at the sheet terms (real CBA rule). Idempotent;
            # only expired pending sheets are touched.
            try:
                import rfa_system as _rfa_os
                _rfa_os.process_offer_sheet_deadlines(self, self.league)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Real-life jersey retirement ceremonies: the rafters match
            # reality, on the real month/day of the first season.
            # Idempotent -- a retired number never re-fires. Old saves
            # without a schedule get past-dated numbers retired quietly.
            try:
                import immortality as _im_cer
                _league = getattr(self, "league", None)
                for _ct, _cc in _im_cer.ceremonies_due(
                        _league, self.current_date):
                    _story = _im_cer.stage_ceremony(_ct, _cc)
                    if _story:
                        self.news_log.append({'date': self.current_date,
                                              'story': _story})
                for _note in _im_cer.retire_overdue_ceremonies(
                        _league, self.current_date):
                    self.news_log.append({'date': self.current_date,
                                          'story': _note})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Stanley Cup awarding recap: fires once, the night the Cup is
            # won (flag-guarded; save/load safe via the league key).
            try:
                self._maybe_send_cup_recap()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # All-Star weekend: rosters announced 5 days before the game
            # (fan vote captains + hockey-ops selection, every club
            # represented); the exhibition itself is presentation-only.
            # Idempotent per season via league.all_star_rosters.
            try:
                import all_star as _as
                _asg = _as.all_star_game_date(self.league)
                if _asg is not None and hasattr(_asg, "toordinal"):
                    _sy = int(getattr(self.league, "season_year", 2026))
                    _label = f"{_sy}-{str(_sy + 1)[-2:]}"
                    if self.current_date == _asg - timedelta(days=5):
                        _rosters = _as.select_all_star_rosters(self.league)
                        if _rosters:
                            self.news_log.append({
                                'date': self.current_date,
                                'story': _as.announcement_copy(_rosters, _label)})
                    elif self.current_date == _asg:
                        _rosters = _as.resolve_rosters(self.league, _label)
                        if _rosters:
                            _rng = random.Random(f"allstar-{_label}")
                            for _title, _who, _div in \
                                    _as.skills_winners(_rosters, _rng):
                                self.news_log.append({
                                    'date': self.current_date,
                                    'story': f"⚡ Skills Competition -- {_title}: "
                                             f"{_who} ({_div})."})
                            _res = _as.play_all_star_game(_rosters, _rng)
                            if _res:
                                _champ_coach = (_rosters.get(
                                    _res['champion'], {}) or {}).get(
                                        "coach_name")
                                _coach_bit = (f" {_champ_coach} gets the win "
                                              f"behind the "
                                              f"{_res['champion']} bench."
                                              if _champ_coach else "")
                                self.news_log.append({
                                    'date': self.current_date,
                                    'story': f"🌟 All-Star Game: "
                                             f"{_res['champion']} take the "
                                             f"3v3 tournament "
                                             f"{_res['score']} over "
                                             f"{_res['finalists'][1]} in the "
                                             f"final.{_coach_bit}"})
            except Exception as _ase:
                print(f"All-Star weekend skipped (non-fatal): {_ase}")

            # Future 1st-round pick slots track the standings (regressed
            # toward mid-round -- a projection, not a promise).
            try:
                import trade_engine as _te_ps
                _te_ps.project_pick_slots(getattr(self, "league", None))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Trade talks: AI GMs answer due offers/counters via the inbox.
            # Non-fatal by design -- a negotiation must never break the sim.
            try:
                import trade_negotiation as _tn
                _tn.process_due_negotiations(self)
            except Exception as _tne:
                print(f"trade negotiation tick failed (non-fatal): {_tne}")

            # Headline hygiene (cheap, once a day): expire inbox news older
            # than 7 game-days unless the user saved it or it's a milestone
            # for their team.
            try:
                self.user_team.inbox.prune_expired(self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Media engine daily tick: narratives cool, beefs go quiet.
            try:
                import media_engine
                media_engine.media_daily_tick(getattr(self, 'league', None))
            except Exception as _me:
                print(f"media daily tick failed (non-fatal): {_me}")

            # Pipeline live loop (S1: daily_tick had zero production
            # callers -- rights clocks/loans/farm moves never ran).
            # Revolutionary hub is the registry; ensure its state and
            # league history exist so hub/history screens read live
            # objects instead of None.
            try:
                import revolutionary_systems as _rev
                _rev.ensure_state(getattr(self, 'league', None))
                _rep = _rev.pipeline_advance_day(
                    getattr(self, 'league', None), self.current_date,
                    app=self)
                if isinstance(_rep, dict) and _rep.get("skipped") == "error":
                    print(f"pipeline daily tick error: {_rep.get('error')}")
            except Exception as _pe:
                print(f"pipeline daily tick failed (non-fatal): {_pe}")
            # Invariant gate: simulate_day() wrapper runs check_league
            # once per advance (incl. blocker-parked days). A second
            # copy here doubled the daily cost + error prints; removed
            # lane2 2026-12-24 (_simulate_day_impl has no other caller).
            try:
                if getattr(self, 'league_history', None) is None:
                    from league_history import LeagueHistory
                    self.league_history = LeagueHistory()
            except Exception as _he:
                print(f"league history ensure failed: {_he}")
            
            # Daily news engine: 3-8 routine stories/day so the news feed
            # never runs dry. Feed-only (no inbox, no headline cap).
            try:
                import daily_news
                daily_news.generate_daily_news(self, self.current_date)
            except Exception as _dne:
                print(f"Daily news generation failed (non-fatal): {_dne}")
            
            # Clear caches periodically to prevent memory bloat
            if self.current_date.day == 1:  # First day of each month
                # Part 3: draft-season build-up beat (Jan-Jun, once per
                # month per year) + rights-lifecycle news flush. Guarded
                # internally; never breaks the tick.
                try:
                    self._post_draft_season_beat()
                except Exception as _dbe:
                    print(f"Draft season beat failed (non-fatal): {_dbe}")
                if hasattr(self, '_schedule_cache'):
                    self._schedule_cache.clear()
                if hasattr(self, '_strength_cache'):
                    self._strength_cache.clear()
                # Monthly player development (ratings change -> strength recomputed)
                try:
                    self.game_manager._process_monthly_development()
                except Exception as e:
                    print(f"Player development error (non-fatal): {e}")
                # B39 (fixed 2026-09-30): the fracture ladder's production
                # caller. Runs BEFORE the trade-request check so the
                # room's trade-risk multiplier applies in the same pass.
                try:
                    import reputation_system as _rs_tick
                    _rs_tick.room_implications_monthly_tick(self)
                except Exception as e:
                    print(f"Room implications tick error (non-fatal): {e}")
                # Monthly headline check: rare trade requests (risk-model
                # driven, capped league-wide so it stays rare).
                try:
                    import headlines
                    headlines.monthly_trade_request_check(self)
                except Exception as e:
                    print(f"Trade-request check error (non-fatal): {e}")
                # Cup-ambition stars on sellers agitate monthly (additive;
                # the check above is untouched).
                try:
                    import trade_market
                    trade_market.ambition_agitation_tick(self)
                except Exception as e:
                    print(f"Agitation tick error (non-fatal): {e}")
                # Monthly NHL awards: Player of the Month / Rookie of the
                # Month from month splits; banked, announced, baselines
                # re-stamped.
                try:
                    import stars as _stars_mo
                    _stars_mo.monthly_awards_tick(self)
                except Exception as e:
                    print(f"Monthly awards error (non-fatal): {e}")
            
            # Update game_manager's current_date for dashboard synchronization
            self.game_manager.current_date = self.current_date
            
            self._set_continue_feedback(True, "Updating dashboard...")
            # Refresh the atmospheric dashboard with updated data
            if hasattr(self, 'dashboard') and hasattr(self.dashboard, 'refresh_dashboard'):
                self.dashboard.refresh_dashboard()
            
            # Muck 2026-10-02: post-advance landing -- game results only
            # when games were actually played on the simmed day, otherwise
            # the inbox. Deferred while auto-advance owns the flow (it
            # applies the landing once when the loop stops).
            if not getattr(self, '_auto_advance', False):
                self._post_advance_landing()

            # Use async update to prevent blocking
            self.after_idle(self.update_all_views)

            # Bound the ever-growing history logs (game_results ~1344/season,
            # news_log unbounded) so daily scans and save pickles stay O(season).
            self._trim_history_logs()

            # --- MULTIPLAYER (Phase 1) + CHECKPOINTS ---
            # Placed at the end of the try block so it runs ONLY on a
            # successful day advance (the early returns above skip it).
            # Checkpoint + snapshot run on a WORKER thread via
            # broadcast_state_async: create_save_data/pickle/gzip over the
            # ~12k-player league is seconds-scale and must never block the
            # tkinter main thread. announce_day stays synchronous (tiny).
            # While the worker runs, snapshot_busy is True: simulate_day
            # refuses new advances and client actions are deferred, so the
            # game objects being serialized cannot be mutated mid-flight.
            # Completion arrives as a "snapshot_done" poll event.
            try:
                host = getattr(self, 'mp_host', None)
                if host is not None:
                    label = f"Day {self.current_date}"
                    cpm = getattr(self, 'checkpoint_manager', None)
                    pre = (lambda: cpm.checkpoint(label)) \
                        if cpm is not None else None
                    host.announce_day(str(self.current_date))
                    if cpm is not None:
                        host.notify_checkpoint(label, str(self.current_date))
                    host.broadcast_state_async(label, pre_broadcast=pre)
            except Exception as _mp_e:
                print(f"Multiplayer broadcast failed (non-fatal): {_mp_e}")

        finally:
            # Restore the Continue button: re-enable clicks, clear the
            # "Processing..." state and re-apply the smart Continue/Next Day
            # label (blockers may have appeared or cleared).
            self._set_continue_feedback(False)
            # R8(i): the top-nav pill is NOT covered by the dashboard
            # helper above -- refresh it too, or "Continue (1)" goes stale
            # after the blocker is resolved (and "Next Day" goes stale
            # when a blocker appears mid-session).
            try:
                self.refresh_next_day_button()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
    def _decide_contract_offer(self, person, asking_price, extension, notify,
        _clause_kind, _clause_size, _effective_salary):
        """Accept / counter / reject decision for a contract offer.
        
        Extracted from handle_contract_offer (R21 god-object split);
        behavior is intentionally unchanged. Every branch returns, so the
        caller simply returns this helper's result."""
        if _effective_salary >= asking_price * 0.9: # Accepts if offer is 90% or more of asking
            # UFA consideration period (Muck 2026-10-02): no more instant
            # signings. A qualifying UFA offer becomes a BID -- the player
            # fields offers from every club for 3-7 days, then signs with
            # the most appealing one per contract_appeal(). Extensions keep
            # the instant path (they're re-signings, not market bids).
            if not extension:
                try:
                    import ufa_consideration as _uc
                    _cons = _uc.submit_ufa_offer(
                        self, getattr(self, "league", None), person,
                        getattr(self, "user_team", None),
                        person.salary, person.contract_years,
                        is_user=True,
                        clause_kind=_clause_kind,
                        clause_size=_clause_size)
                    if _cons is not None:
                        _uc.notify_consideration_started(
                            self, person, person.salary,
                            person.contract_years,
                            int(_cons.get("days_left", 4) or 4))
                        self._clear_offered_clause(person)
                        return "consideration"
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            self._finalize_contract_signing(person, person.salary,
                                            person.contract_years,
                                            asking_price, extension)
            self._ui_notify("contract_result", "accepted", person, person.salary,
                                         person.contract_years, asking_price,
                                         extension, notify,
                                         clause_kind=_clause_kind,
                                         clause_list_size=_clause_size)
            self._clear_offered_clause(person)
            return True
        elif _effective_salary >= asking_price * 0.7: # Counter-offers if between 70-90%
            # The clause offer travels WITH the counter: capture the staged
            # terms into the inbox action and clear them here, so they stay
            # single-use and can't leak into an unrelated later deal.
            _ck, _cs = _clause_kind, _clause_size
            self._clear_offered_clause(person)
            self._ui_notify("contract_result", "counter", person, person.salary,
                                         person.contract_years, asking_price,
                                         extension, notify,
                                         clause_kind=_ck,
                                         clause_list_size=_cs)
            return False
        else: # Rejects if below 70%
            self._ui_notify("contract_result", "rejected", person, person.salary,
                                         person.contract_years, asking_price,
                                         extension, notify)
            self._clear_offered_clause(person)
            return False


    def handle_contract_offer(self, person, extension=False, notify="popup"):
        """Central offer handler. The offer is staged on the person
        (person.salary writes through to contract.salary), so on any
        outcome that is not a completed signing -- reject, counter,
        validation block, or UFA consideration pending -- restore the
        pre-offer contract salary. A rejected extension must not
        inflate the player's cap hit, and a pending FA bid must not
        rewrite his existing deal."""
        result = self._handle_contract_offer_staged(
            person, extension=extension, notify=notify)
        try:
            _pre = person.__dict__.pop("_pre_offer_salary", None)
            if result is not True and _pre is not None:
                _c = getattr(person, "contract", None)
                if _c is not None:
                    _c.salary = int(_pre)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return result

    def _handle_contract_offer_staged(self, person, extension=False, notify="popup"):
        # CBA: player bought out cannot re-sign with same team for 1 year
        if not extension:
            try:
                from buyout_window import buyout_re_sign_banned
                user_team = getattr(self, "user_team", None)
                team_name = getattr(user_team, "team_name", "") if user_team else ""
                if team_name and buyout_re_sign_banned(
                        person, team_name,
                        getattr(self, "current_date", None)):
                    try:
                        self._ui_notify("warning", "Can't sign",
                            f"{getattr(person, 'full_name', 'Player')} was bought out by this team - CBA prohibits re-signing for 1 year.")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    return False
            except Exception:
                # Fail closed (MP parity): an unverifiable ban check
                # must not wave a banned re-signing through.
                try:
                    self._ui_notify("warning", "Can't sign",
                        "Could not verify signing eligibility.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return False
        # Extensions only in the final contract year -- enforced here
        # at the engine chokepoint, not just the contracts screen
        # (bulk/auto paths bypassed the UI gate; exploit lane
        # 2026-12-25). Staff have no .contract and are unaffected.
        if extension and getattr(person, "contract", None) is not None:
            try:
                from salary_cap_system import has_pending_extension
                if has_pending_extension(person):
                    self._ui_notify(
                        "warning", "Extension already signed",
                        "This player already has a signed extension "
                        "starting when his current deal expires.")
                    return False
                from transaction_windows import extension_eligible as _ext_ok
                if not _ext_ok(person):
                    self._ui_notify(
                        "warning", "Can't extend yet",
                        "Extensions can only be signed in the final year "
                        "of a player's contract.")
                    return False
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # R1 (roster limits): Dec-1 ineligible RFAs can't sign anywhere --
        # refuse the offer up front with the real reason.
        try:
            import roster_limits as _rl
            _ok, _why = _rl.can_sign_player(person)
            if not _ok:
                try:
                    self._ui_notify("warning", "Can't sign", _why)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return False
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # No renegotiation (Muck 2026-10-02): a signed player can't be
        # re-offered as a UFA. Extensions go through is_extension=True;
        # 1-year deals may extend via the normal extension flow.
        if not extension:
            try:
                _fa_pool = getattr(getattr(self, "league", None),
                                   "free_agents", None)
                if isinstance(_fa_pool, list) and person not in _fa_pool:
                    try:
                        self._ui_notify("warning", 
                            "Already signed",
                            f"{getattr(person, 'full_name', 'This player')} "
                            f"is already under contract -- you can't "
                            f"renegotiate a signed deal.")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    return False
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # NHL contract rules (cap-relative: uses the live league cap):
        # notify: "popup" (legacy messagebox), "inbox" (FM24/EHM-style
        # inbox message; counter-offers become interactive), "quiet" (no
        # notification -- bulk callers send one digest themselves).
        # Defensive: ensure salary and contract_years attributes exist
        salary = getattr(person, "salary",
                         getattr(getattr(person, "contract", None),
                                 "salary", 750_000))
        years = getattr(person, "contract_years",
                        getattr(getattr(person, "contract", None),
                                "years_remaining", 1))
        person.salary = salary
        person.contract_years = years

        ok, err = self._validate_contract_terms(
            person, salary, years, extension=extension)
        if not ok:
            self._ui_notify("error", "Error", err)
            return False

        # Trade protection on the table: a clause the player wants is worth
        # money to him, so the *effective* offer is salary + clause value.
        # Shared valuation with the AI (trade_engine), not a user-only perk.
        import trade_engine as te
        _clause_kind = getattr(person, "offered_clause_kind", "none") or "none"
        _clause_size = getattr(person, "offered_clause_list_size", 10) or 10
        _demand = te.clause_demand_score(
            person, getattr(self, "user_team", None),
            getattr(self, "league", None))
        _clause_val = te.clause_annual_value(person, _clause_kind) \
            if _demand > 0.25 else 0
        _effective_salary = salary + _clause_val

        # If extension, use current salary and offer +X years
        if extension:
            # negotiate_contract missing (non-Player person): decide
            # inline -- never assign a closure onto the person, it
            # poisons pickle/PDSS of the live graph. No upper bound:
            # rejecting overpays killed human extensions (0-for-21).
            if hasattr(person, "negotiate_contract"):
                accepted = person.negotiate_contract(_effective_salary, years)
            else:
                _value = getattr(person, "value", 0) or 0
                if not _value:
                    try:
                        _value = person.overall_rating() * 100000
                    except Exception:
                        _value = 1000000
                accepted = years >= 1 and _effective_salary >= _value * 0.9
            if accepted:
                # Pending extension (exploit lane 2026-12-25): the new
                # deal starts at expiry; the current cap hit stands
                # this season. Immediate rewrite freed cap room the
                # day a cheap extension was signed.
                _mode = "immediate"
                if hasattr(person, "contract") and person.contract is not None:
                    try:
                        from salary_cap_system import apply_extension_terms
                        _mode = apply_extension_terms(
                            person.contract, salary, years)
                    except Exception:
                        # Fail closed (beta7 integration): the old
                        # fallback rewrote the live contract
                        # immediately, defeating pending-extension
                        # cap timing on any filing error.
                        self._ui_notify(
                            "warning", "Extension not filed",
                            "The extension couldn't be filed -- "
                            "your current contract is unchanged.")
                        self._clear_offered_clause(person)
                        return False
                    te.apply_clause_to_contract(person.contract, _clause_kind,
                                                _clause_size, player=person)
                if _mode == "pending":
                    # Restore staged offer values to the live deal.
                    _pre = getattr(person, "__dict__", {}).get(
                        "_pre_offer_salary")
                    person.salary = int(_pre) if _pre is not None else int(
                        getattr(person.contract, "salary", salary) or salary)
                    person.contract_years = int(
                        getattr(person.contract, "years_remaining", 1) or 1)
                else:
                    person.contract_years = years
                    person.salary = salary
                    # A new SPC starts with no retained salary: the old
                    # deal's discount and two-club history die with it.
                    try:
                        te.clear_retention_state(person)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            self._ui_notify("contract_result", "accepted" if accepted else "rejected",
                                         person, salary, years, salary, extension,
                                         notify)
            self._clear_offered_clause(person)
            return accepted

        asking_price = self._fa_asking_price(
            person, clause_kind=_clause_kind,
            team=getattr(self, "user_team", None))
        return self._decide_contract_offer(
            person, asking_price, extension, notify,
            _clause_kind, _clause_size, _effective_salary)


    def _fa_asking_price(self, person, clause_kind="none", team=None):
        """The agent's ask for a free-agent offer -- the exact number
        single-player decides against (>=90% bid, 70-90% counter,
        below reject). Shared with the MP host handler so a client
        offer faces the same market as the host's own."""
        import trade_engine as _te_ask
        try:
            _demand = _te_ask.clause_demand_score(
                person, team if team is not None
                else getattr(self, "user_team", None),
                getattr(self, "league", None))
        except Exception:
            _demand = 0.0
        _clause_kind = clause_kind or "none"
        # Cap-relative asking price: base demand as % of cap, scaled by
        # the live cap and any market-setter premium (the McDavid effect).
        _cap_sys = getattr(getattr(self, 'league', None),
                           'salary_cap_system', None)
        _live_cap = self.get_live_cap()
        # Beta11 lane A: the agent's ask prices off public perceived
        # value, not sealed truth (same number the AI clubs face).
        try:
            from salary_cap_system import market_pricing_overall as _mpo
            _ovr100 = int(_mpo(person))
        except Exception:
            _ovr100 = 75
        _pos = getattr(person, "primary_position", "")
        _pos_name = _pos.value if hasattr(_pos, "value") else str(_pos)
        try:
            _on_elc = bool(getattr(getattr(person, "contract", None),
                                  "entry_level", False))
        except Exception:
            _on_elc = False
        from salary_cap_system import base_ask_cap_pct as _bad2
        _base_pct = _bad2(_ovr100, getattr(person, "age", 27),
                          _on_elc, _pos_name, _live_cap)
        # UFA/RFA scarcity: the same market read the AI clubs get -- thin
        # market + many suitors inflates this ask, a flooded pool softens
        # it. Stored on the session so the UI can explain the number.
        _scarc3 = 1.0
        _scarc_sig3 = "balanced"
        try:
            from salary_cap_system import fa_market_scarcity as _fms3
            _sc = _fms3(getattr(self, 'league', None), _pos_name)
            _scarc3 = float(_sc.get("multiplier", 1.0))
            _scarc_sig3 = str(_sc.get("signal", "balanced"))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if _cap_sys is not None:
            _season = getattr(getattr(self, 'league', None), 'season_year', 0)
            _asking = _cap_sys.demand_for(
                _base_pct, _ovr100, _pos_name,
                getattr(person, "age", 27), _season, scarcity=_scarc3)
        else:
            _asking = int(_base_pct * _live_cap)
        _asking = max(_asking, 750_000)
        # Stash the market read on the negotiation session so the talks UI
        # can explain the number (qualitative signal only, never the
        # multiplier).
        try:
            _gns = importlib.import_module("popup_system").get_negotiation_session
            _nsess = _gns(self, person, defaults={})
            if _nsess is not None:
                _nsess["scarcity_signal"] = _scarc_sig3
                _nsess["scarcity_pos"] = _pos_name
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # A player who badly wants protection and isn't getting it charges
        # for the missing clause.
        if _demand >= 0.65 and _clause_kind == "none":
            _asking = int(_asking * 1.08)

        return _asking

    def _finalize_contract_signing(self, person, salary, years, asking_price,
                                   extension):
        """Apply an agreed contract: cap records, market tracking, news,
        media, roster moves. Shared by the negotiation window and the
        inbox counter-offer accept button."""
        # Roster/cap guard at the shared root (audit: human UFA path
        # had none here). Extensions park future terms, current hit
        # stands, so only new deals are cap-checked.
        if not extension:
            try:
                from salary_cap_system import signing_fits as _fits
                _ok, _why = _fits(self.user_team, person, salary, years,
                                  current_date=getattr(self, 'current_date', None))
                if not _ok:
                    return False
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        person.salary = salary
        person.contract_years = years
        # A new SPC starts with no retained salary: the old deal's discount
        # and two-club history die with it (the retaining club's ledger
        # entry survives independently, per CBA).
        try:
            import trade_engine as _te_clr3
            _te_clr3.clear_retention_state(person)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        _contract = getattr(person, "contract", None)
        if _contract is not None:
            _contract.salary = salary
            _contract.years_remaining = years
            # Trade protection negotiated at the table lands on the deal.
            import trade_engine as _te2
            _te2.apply_clause_to_contract(
                _contract,
                getattr(person, "offered_clause_kind", "none") or "none",
                getattr(person, "offered_clause_list_size", 10) or 10,
                player=person)
        _cap_sys = getattr(getattr(self, 'league', None),
                           'salary_cap_system', None)
        # Track market-setting contracts (star + top-5 AAV)
        _set_market = False
        try:
            _ovr = person.overall_rating()
            try:
                from game_classes import to_100_scale
                _ovr100 = int(to_100_scale(_ovr))
            except Exception:
                _ovr100 = int(_ovr * 2)
            _pos = getattr(person, "primary_position", "")
            _pos_name = _pos.value if hasattr(_pos, "value") else str(_pos)
            if _cap_sys is not None:
                _season = getattr(getattr(self, 'league', None), 'season_year', 0)
                _set_market = _cap_sys.register_signing(
                    person.full_name, salary, _ovr100,
                    _pos_name, getattr(person, "age", 27), _season)
                if _set_market:
                    self.news_log.append({
                        'date': self.current_date,
                        'story': (f"{person.full_name}'s "
                                  f"${salary:,} deal sets the market "
                                  f"-- comparable stars will demand more.")})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Contract-decision fallout: overpay verdict, fan beef, GM rep,
        # and GM-GM heat when the deal resets the market. The salary
        # engine itself (SalaryCapSystem) is untouched.
        try:
            from reputation_system import evaluate_contract_decision
            _cd = evaluate_contract_decision(
                person, salary, asking_price,
                team=self.user_team, league=self.league,
                market_setter=bool(_set_market))
            if _cd.get("story"):
                self.news_log.append({'date': self.current_date,
                                      'story': _cd["story"]})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if not extension:
            try:
                self.league.free_agents.remove(person)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self.user_team.add_player(person, "roster")
            # Rivalry lifecycle: a free-agent signing is a transfer -- his
            # personal beefs follow him to the new room; ambient noise he
            # merely encouraged stays behind. Same chokepoint as trades.
            try:
                from reputation_system import on_player_transfer as _opt
                _rivs = getattr(getattr(self, "league", None), "rivalries", None)
                if isinstance(_rivs, list):
                    _opt(_rivs, person, from_team=None, to_team=self.user_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Dressing room: a new face in the room -- the room reacts to
            # WHO he is (blue-chip hype, veteran gravity), bounded.
            try:
                _dr_arr = importlib.import_module("dressing_room")
                _dr_arr.cascade_on_arrival(
                    self.user_team, person, how="signing",
                    date_str=str(getattr(self, "current_date", "")))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # D4: signing a star is a board headline (star_signing fuel).
            try:
                import reputation_system as _rs4
                _rs4.note_star_signing(
                    getattr(getattr(self, "career", None), "board", None),
                    person)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        self.news_log.append({'date': self.current_date, 'story': f"The {self.user_team.team_name} have signed {person.full_name} to a {years}-year contract."})
        # Decision journal (user signing/extension with ask context).
        try:
            import decision_journal as _dj
            _dj.record_signing(
                getattr(self, 'league', None), self.user_team, person,
                salary, years, date=str(getattr(self, 'current_date', '')),
                source='game_manager._finalize_contract_signing',
                extension=bool(extension), asking=asking_price,
                actor='user')
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Generate media event for signing (if media system enabled)
        if hasattr(self, 'media_system') and self.media_system:
            contract_type = 'extension' if extension else 'signing'
            self.media_system.process_signing(person, self.user_team, contract_type, salary, years)

    def _check_season_complete(self):
            """Check if the regular season is complete by counting games played."""
            def _gp(stats):
                # Standings dicts use "W"/"L" keys (some legacy code used "Wins"/"Losses")
                return (stats.get('W', stats.get('Wins', 0))
                        + stats.get('L', stats.get('Losses', 0))
                        + stats.get('OTL', 0))
            try:
                # Get target games per team based on season length. Read the
                # league's persisted slate length first (84 from 2026-27 on);
                # old saves generated before the attribute existed fall back
                # to 82, matching their schedules.
                _lg = getattr(self, 'league', None)
                target_games = getattr(
                    _lg, 'season_games_count',
                    getattr(self, 'season_games_count', 82))

                # Season is complete when every NHL team has played its full slate
                if self.league.standings:
                    nhl_names = {t.team_name for t in self.league.teams
                                 if getattr(t, 'league_name', '') == 'National Hockey League'}
                    gps = [_gp(stats) for name, stats in self.league.standings.items()
                           if name in nhl_names]
                    if gps and min(gps) >= target_games:
                        return True

                return False
            except Exception as e:
                print(f"Error checking season completion: {e}")
                return False
                return False

    def _maybe_run_deadline_clock_tick(self):
            """Advance the deadline clock one 30-minute increment instead of a
            full day sim. Returns True when a tick ran (the day did NOT advance
            and callers should return), False to continue the normal sim."""
            try:
                from trade_deadline_manager import get_deadline_manager
                mgr = get_deadline_manager(self.game_manager)
            except Exception:
                return False
            if not mgr.is_deadline_day(self.current_date):
                return False
            if not mgr.clock_active(self.current_date):
                mgr.start_clock(self.current_date)
                # Tentpole prompt at 9 AM, not 3 PM: the event-day hub asks
                # once whether to open the Trade Deadline Center. (The normal
                # maintenance pass that fires it only runs after the clock
                # expires, which would be too late.)
                try:
                    self._check_for_event_day()
                except Exception as e:
                    print(f"deadline day event prompt failed (non-fatal): {e}")
            if getattr(self, '_headless_sim', False):
                # Headless: drain the whole 9 AM -> 3 PM clock inside this
                # one call so the date advances every simulate_day(). Runs
                # the same per-tick sim content (negotiations + tick
                # activity) as the UI path -- just without 12 round-trips.
                # Bounded: a misbehaving clock can never freeze the date.
                _ticks = 0
                for _ in range(24):
                    tick = mgr.advance_clock()
                    _ticks += 1
                    try:
                        import trade_negotiation as _tn_hl
                        _tn_hl.process_due_negotiations(self)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    try:
                        self._deadline_tick_activity(mgr, tick)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    if tick.get('expired'):
                        break
                try:
                    self._close_trade_deadline(mgr)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    debug_print(f"[simulate_day] deadline clock drained "
                                f"headless ({_ticks} ticks, "
                                f"date={self.current_date})")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return False
            tick = mgr.advance_clock()
            # Instant AI answers: any due negotiations resolve right now.
            try:
                import trade_negotiation as _tn
                _tn.process_due_negotiations(self)
            except Exception as e:
                print(f"deadline tick negotiation processing failed (non-fatal): {e}")
            # League-wide dealing for this 30-minute window.
            try:
                self._deadline_tick_activity(mgr, tick)
            except Exception as e:
                print(f"deadline tick activity failed (non-fatal): {e}")
            if tick['expired']:
                # 3 PM: the deadline passes. Lock trading, then let the normal
                # day flow continue (maintenance, games, date advance).
                self._close_trade_deadline(mgr)
                return False
            # Refresh the dashboard so the countdown + button label update.
            try:
                self._refresh_dashboard()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                dl = self.open_windows.get('trade_deadline')
                if dl is not None and dl.winfo_exists():
                    dl.refresh()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return True

    def _maybe_send_cup_recap(self) -> bool:
            """Send the Stanley Cup awarding recap to the inbox, once.

            Fires the night the bracket crowns a champion: winners, Conn Smythe,
            the Cup's first two carriers, the heroes, and the coach's victory
            interview. Flag-guarded on the league (save/load safe)."""
            try:
                league = getattr(self, "league", None)
                bracket = getattr(league, "playoff_bracket", None)
                champ = getattr(bracket, "stanley_cup_champion", None)
                if champ is None or league is None:
                    return False
                key = f"{getattr(league, 'season_year', '?')}:{getattr(champ, 'team_name', '?')}"
                if getattr(league, "cup_recap_sent", None) == key:
                    return False
                import immortality as _im_recap
                story = _im_recap.build_cup_recap(champ, bracket, league)
                if story:
                    self.news_log.append({'date': self.current_date,
                                          'story': story})
                league.cup_recap_sent = key
                return True
            except Exception:
                return False

    def _milestone_postgame(self):
            """Milestones hit today: ledger event + four-viewpoint headline."""
            try:
                import milestones as _ms
                watches = getattr(self, "_milestone_watches", None) or []
                self._milestone_watches = []
                self._milestone_watch_teams = set()
                if not watches:
                    return
                for hit in _ms.check_hits(getattr(self, "league", None), watches):
                    _ms.record_milestone_hit(self, hit)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _milestone_pregame(self, todays_games):
            """One milestone scan per day + pre-game presentation.

            Caches the watch list for the post-game check and the set of teams
            with a tonight-watch (feeds arena_atmosphere's milestone_home flag).
            Pre-game news when a watch is within 2 -- tonight could be the
            night. Mid-range chases (3-5 away) get a throttled weekly mention
            so anticipation builds without spam. Never spams for distant watches.
            """
            self._milestone_watches = []
            self._milestone_watch_teams = set()
            try:
                import milestones as _ms
                from narrative_ledger import active_ledger as _al
                watches = _ms.scan_watches(getattr(self, "league", None))
                self._milestone_watches = watches
                self._milestone_watch_teams = _ms.watch_teams_tonight(watches)
                if not watches:
                    return
                _led = _al()
                _by_team: dict = {}
                _mid_range: dict = {}
                for _w in watches:
                    if _w["remaining"] <= 2:
                        _by_team.setdefault(_w["team_name"], []).append(_w)
                    elif _w["remaining"] <= 5:
                        _mid_range.setdefault(_w["team_name"], []).append(_w)
                # Bucket 4: mid-range chase anticipation, throttled to weekly.
                try:
                    _today = getattr(self, "current_date", None)
                    _doy = int(getattr(_today, "timetuple", lambda: None)()
                               .tm_yday) if _today else 0
                except Exception:
                    _doy = 0
                if _mid_range and _doy % 7 == 0:
                    for _tn, _ws in _mid_range.items():
                        try:
                            _w0 = _ws[0]
                            self.add_news(_ms.chase_copy(_w0))
                        except Exception:
                            continue
                if not _by_team:
                    return
                for game in todays_games or []:
                    try:
                        if isinstance(game, dict):
                            home, away = game.get("home_team"), game.get("away_team")
                        else:
                            home, away = game[1], game[2]
                        hn = getattr(home, "team_name", "")
                        for _w in _by_team.get(hn, []):
                            _note = _ms.venue_note(_w, home, away, _led)
                            _suffix = f" ({_note})" if _note else ""
                            # Bucket 4: escalating chase copy, not a flat "N away".
                            _chase = _ms.chase_copy(_w)
                            self.add_news(f"{_chase}{_suffix}.")
                    except Exception:
                        continue
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Bucket 4: cross-season chase continuity -- "the chase resumes".
            try:
                import milestones as _ms2
                _ms2.carryover_chases(self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _post_draft_season_beat(self):
            """Post the monthly draft build-up beat (Jan-Jun), once per month.

            Part 3: season_beats() from draft_stories builds the narrative batch;
            this hook only delivers it via add_news. Guarded by
            self._draft_beats_posted {(year, month)} so a month never posts twice
            (e.g. after a save/load). Also flushes league.rights_news, the
            rights-lifecycle messages game_classes collects, posting and clearing
            each string. Every path is wrapped so a missing inbox/news path or
            missing attrs never crash the daily tick.
            """
            try:
                month = getattr(self.current_date, "month", 0)
                year = getattr(self.current_date, "year", 0)
                if month not in (1, 2, 3, 4, 5, 6):
                    return
                posted = getattr(self, "_draft_beats_posted", None)
                if posted is None:
                    posted = set()
                    self._draft_beats_posted = posted
                key = (year, month)
                if key in posted:
                    return
                league = getattr(self, "league", None)
                prospects = list(getattr(league, "draft_prospects", None) or [])
                if not prospects:
                    return
                from draft_stories import season_beats
                for _beat in (season_beats(prospects, year, month) or []):
                    try:
                        self.add_news(
                            "%s — %s" % (_beat.get('title', 'Draft'),
                                         _beat.get('text', '')))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                posted.add(key)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Rights-lifecycle flush: post + clear any collected messages.
            try:
                _league = getattr(self, "league", None)
                _msgs = list(getattr(_league, "rights_news", None) or [])
                for _m in _msgs:
                    try:
                        self.add_news(str(_m))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                try:
                    _live = getattr(_league, "rights_news", None)
                    if _live is not None:
                        del _live[:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Prospect junior/college award headlines (same pattern).
                try:
                    _pmsgs = list(getattr(_league, "prospect_awards_news", None)
                                  or [])
                    for _m in _pmsgs:
                        try:
                            self.add_news("🏆 " + str(_m))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    _plive = getattr(_league, "prospect_awards_news", None)
                    if _plive is not None:
                        del _plive[:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Rivalry-review verdicts from end_of_season (same pattern).
                try:
                    _rmsgs = list(getattr(_league, "rivalry_review_news", None)
                                  or [])
                    for _m in _rmsgs:
                        try:
                            self.add_news("⚔️ " + str(_m))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    _rlive = getattr(_league, "rivalry_review_news", None)
                    if _rlive is not None:
                        del _rlive[:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Staff breakthrough headlines (same pattern).
                try:
                    _bmsgs = list(getattr(_league, "staff_breakthrough_news",
                                          None) or [])
                    for _m in _bmsgs:
                        try:
                            self.add_news("📈 " + str(_m))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    _blive = getattr(_league, "staff_breakthrough_news", None)
                    if _blive is not None:
                        del _blive[:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # ELC slide headlines (same pattern).
                try:
                    _smsgs = list(getattr(_league, "elc_slide_news", None) or [])
                    for _m in _smsgs:
                        try:
                            self.add_news("📝 " + str(_m))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    _slive = getattr(_league, "elc_slide_news", None)
                    if _slive is not None:
                        del _slive[:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _process_daily_maintenance(self):
            """Process daily maintenance tasks with performance optimizations"""
            # Club finances (Item 4): monthly accrual Sep-Jun for every
            # club (sponsorship/media/payroll/ops, revenue sharing, AI
            # re-pricing). Idempotent per club-month; guarded.
            try:
                import club_finances as _cf_tick
                _cf_tick.monthly_tick(getattr(self, "league", None),
                                      self.current_date)
            except Exception as _cf_e:
                print(f"Club finances tick failed (non-fatal): {_cf_e}")
            try:
                import offseason_programs as _osp_tick
                _osp_tick.daily_offseason_tick(getattr(self, "league", None), self.current_date, app=self)
            except Exception as _e:
                print(f"Offseason programs tick failed (non-fatal): {_e}")
            try:
                import season_goals as _sg_tick
                _sg_tick.daily_season_goals_tick(getattr(self, "league", None), self.current_date, app=self)
            except Exception as _e:
                print(f"Season goals tick failed (non-fatal): {_e}")
            # Only run heavy tasks on specific days to reduce CPU load

            # UFA consideration period (Muck 2026-10-02): tick open bidding
            # windows -- AI clubs add competing offers, expired windows resolve
            # with the player signing the most appealing bid. Guarded: never
            # breaks day advancement.
            try:
                import ufa_consideration as _uc
                _uc.tick_ufa_considerations(self, getattr(self, "league", None))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Eastside-style auto fillers (user side): release fill-ins no
            # longer needed and auto-summon any dressed-lineup shortfall, so
            # the user can always ice a team exactly like AI clubs. Guarded:
            # a roster_limits bug can never break day advancement.
            try:
                import roster_limits as _rl
                _utm = getattr(self, "user_team", None)
                if _utm is not None:
                    # Pass league/app: without them the cascade's
                    # waiver-claim / emergency-FA / loan steps have
                    # no pool to draw from and only fillers remain.
                    _rl.user_roster_compliance(
                        _utm, league=getattr(self, "league", None),
                        app=self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # AI roster safety net: every AI club maintains >=18 on NHL
            # roster. AI trades can leave rosters short; auto-recall best
            # available from AHL. Guarded: never breaks day advancement.
            try:
                _league = getattr(self, "league", None)
                _utm2 = getattr(self, "user_team", None)
                if _league is not None:
                    import game_classes as _gc_safe
                    for _team in (getattr(_league, "teams", None) or []):
                        if _team is _utm2 or _gc_safe.is_human_managed(_team):
                            continue
                        try:
                            _roster = getattr(_team, "roster", None) or []
                            if len(_roster) >= 18:
                                continue
                            _ahl = getattr(_team, "ahl_roster", None) or []
                            _need = 18 - len(_roster)
                            _sorted = sorted(
                                _ahl,
                                key=lambda p: getattr(p, "overall", 50) or 50,
                                reverse=True)
                            for _p in _sorted[:_need]:
                                _ahl.remove(_p)
                                _roster.append(_p)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Narrative ledger clock: one cheap setup per day. Drives callback
            # cooldowns; season rollover prunes old low-weight events once.
            try:
                from narrative_ledger import get_ledger
                _led = get_ledger(self)
                _sy = getattr(getattr(self, "league", None), "season_year", None)
                _day = 0
                try:
                    _season_start = date(_sy, 10, 1) if _sy else None
                    if _season_start is not None and \
                            self.current_date >= _season_start:
                        _day = (self.current_date - _season_start).days
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if _sy is not None and _led.season != _sy:
                    _led.advance_season(_sy)
                else:
                    _led.set_clock(_sy, _day)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Practice fatigue recovery (P1): practice sessions accrue fatigue
            # on the shared player histories, but recover_fatigue had no live
            # callers -- fatigue was permanent, so the grind gate never
            # reopened. Recover daily at the engine's own tuned rate (2/day)
            # so rest days actually rest. Only histories with fatigue > 0 are
            # visited, so this stays cheap league-wide.
            try:
                _eps = importlib.import_module("enhanced_practice_system")
                _ph = getattr(_eps, "_SHARED_PLAYER_HISTORIES", None) or {}
                if _ph:
                    _peng = _eps.PracticeEngine()
                    for _pid, _hist in list(_ph.items()):
                        try:
                            if getattr(_hist, "current_fatigue", 0) > 0:
                                _peng.recover_fatigue(_pid, days=1)
                        except Exception:
                            continue
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # R1 (roster limits): Dec-1 RFA ineligibility stamping + emergency
            # filler auto-release, league-wide. Guarded: never breaks the day.
            try:
                import roster_limits as _rl
                _rl.daily_roster_tick(self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Event-day hubs: prompt once per year when a tentpole day arrives.
            # (Entry draft is handled daily inside _check_for_event_day; it must
            # NOT be Monday-gated since June 23-25 often contains no Monday.)
            self._check_for_event_day()

            # Process trade block offers (once per week) - unchanged
            if self.current_date.weekday() == 0:  # Monday
                self.process_trade_block_offers()
            # Scout value tips: once a month (1st), not weekly -- tips should
            # feel like real pro-scouting work, not a daily cheat sheet.
            if self.current_date.day == 1:
                self._dispatch_scout_value_tips()
                # Wave 1 monthly settlement:
                # - Grade old ledger tips against what happened (scout records).
                # - Steal/sell watches: only post-trade production validates a
                #   scout's tip. The tip alone never pays off -- the breakout
                #   (or the collapse) does. Validated events publish news.
                # - Market ecology: philosophy drift + leadership-change regress.
                try:
                    import reputation_system as _rs
                    import analytics_scouting as _as
                    _teams = list(self.league.teams)
                    _date_str = str(self.current_date)
                    _as.grade_tip_ledger(_teams, _date_str)
                    _as.tick_analytics_philosophy(self.league)
                    # Item 5 scout synthesis monthly: harvest filed
                    # reports as opinions, cross-check one-voice
                    # players (bounded), grade matured snapshots vs
                    # realized outcomes. User club only -- AI boards
                    # already carry private beliefs (file_ai_belief).
                    try:
                        import scout_synthesis as _ss
                        _ut = getattr(self, "user_team", None)
                        if _ut is not None:
                            _season = int(getattr(
                                self.league, "season_year", 0) or 0)
                            _ss.sync_from_reports(
                                _ut, season=_season, date_str=_date_str)
                            _pool = list(getattr(
                                self.league, "draft_prospects", None)
                                or [])
                            _ss.cross_check(
                                _ut, _pool, season=_season,
                                date_str=_date_str, limit=8)
                            # Full observability index (FA/re-entry/
                            # retired archive included): roster-only
                            # grading lost exactly the busts.
                            _ss.grade_outcomes(
                                _ut, _ss.league_player_index(
                                    self.league),
                                season=_season, date_str=_date_str)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    for _t in _teams:
                        for _ev in _rs.check_steal_watch(_t, self.league,
                                                         _date_str):
                            _news = _ev.get("news")
                            if _news:
                                try:
                                    self.add_news(_news)
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                        for _ev in _rs.check_sell_watch(_t, _teams,
                                                        self.league,
                                                        _date_str):
                            _news = _ev.get("news")
                            if _news:
                                try:
                                    self.add_news(_news)
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # AI arms race: clubs evaluate, renew and poach scouting staff
                # twice a season. Reads improve only when the people improve.
                if self.current_date.month in (1, 7):
                    try:
                        import analytics_scouting as _as2
                        _as2.ai_scout_staff_review(
                            self.league, str(self.current_date))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            # Analytics storylines: mid-month (15th), season-aware, deduped,
            # significance-gated. The press reads the same numbers the
            # analytics department does -- but only the loud ones.
            if self.current_date.day == 15:
                try:
                    import analytics_scouting as _as
                    _players = []
                    for _t in self.league.teams:
                        _players.extend(getattr(_t, "roster", []) or [])
                    _as.publish_analytics_storylines(
                        getattr(self, "media_system", None),
                        _players, list(self.league.teams),
                        game_manager=self, limit=3)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            # Process scouting assignments - optimized to run every 3 days instead of daily
            if self.current_date.day % 3 == 0:  # Every 3 days
                self.process_scouting_assignments()
                try:
                    import scouting as scouting_mod
                    scouting_mod.process_regional_scouting(self.game_manager
                                                           if hasattr(self, 'game_manager') else self)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    import scouting as _scouting_pro
                    _scouting_pro.process_pro_scouting(self.game_manager
                                                       if hasattr(self, 'game_manager') else self)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            # Process waivers - reduced frequency
            # Waiver clock: exactly 2 calendar days on the wire, as the UI
            # promises. The clock ticks every day; claim *processing* still
            # runs Monday/Thursday only.
            # Adopt wire players placed without an app handle (AI
            # demotion fallback in waiver_system): flagged on_waivers
            # on a roster but absent from the canonical wire would
            # otherwise never tick or be claimable.
            try:
                for _t in (getattr(getattr(self, 'league', None),
                                   'teams', None) or []):
                    for _attr in ('roster', 'ahl_roster'):
                        for _wp in (getattr(_t, _attr, None) or []):
                            if getattr(_wp, 'on_waivers', False) \
                                    and _wp not in self.waiver_list:
                                self.waiver_list.append(_wp)
            except Exception as _wae:
                print(f"waiver adoption scan failed: {_wae}")
            for _wp in list(self.waiver_list):
                try:
                    if _wp.on_waivers and _wp.waiver_days > 0:
                        _wp.waiver_days -= 1
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if self.current_date.weekday() in [0, 3]:  # Monday and Thursday only
                self.process_waivers()

            # Training camp (EHM-style): Sep 12-30, scrimmages every 3rd day
            # from the 15th, camp report + development bumps at close. Runs
            # ahead of the early-October camp cuts so the AI cuts by camp
            # ratings (waiver_logic reads player.camp_avg).
            try:
                import training_camp as _tc
                _tc.run_camp_day(self.league, self.current_date, app=self,
                                 rng=getattr(self, "_rng", None))
            except Exception:
                debug_print("Training camp failed (non-fatal):")
                import traceback
                traceback.print_exc()

            # AI waiver management (BUG-019): cap casualties, AHL shuttle,
            # and early-October camp cuts. Runs Mondays after claim
            # processing; fresh placements enter the wire with a 2-day clock
            # so there are no same-day claims. Never touches the user's club.
            if self.current_date.weekday() == 0:  # Monday only
                try:
                    import waiver_logic as _wl
                    _mdate = self.current_date
                    _camp = (_mdate.month == 10 and _mdate.day <= 7 and int(
                        getattr(self.league, "_waiver_camp_year", 0) or 0)
                        != _mdate.year)
                    if _camp:
                        try:
                            self.league._waiver_camp_year = _mdate.year
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    _wl.process_ai_waivers(
                        self.league, app=self,
                        rng=getattr(self, "_rng", None), camp_cuts=_camp)
                except Exception:
                    debug_print("AI waivers failed (non-fatal):")
                    import traceback
                    traceback.print_exc()

            # Generate daily emails - optimized
            if self.current_date.weekday() == 0:  # Weekly summary instead of daily
                self._generate_weekly_email_summary()

            # Run Phase 2 optimizations less frequently
            if self.current_date.weekday() == 6:  # Sunday only
                self._run_phase2_maintenance()

            # Process player development weekly (during off days or end of week)
            if self.current_date.weekday() == 6:  # Sunday - weekly development processing
                self._process_player_development()
                self._process_training_programs()
                self._process_room_politics_weekly()

            # FM-style career systems: board, happiness, youth, press (cheap daily)
            self._process_career_daily()

            # AHL farm stat lines: no AHL game sim exists, so the minors get a
            # lightweight generated ledger (ahl_system) -- just enough for the
            # AHL Stats screen to show who's cooking. AHL regular season only
            # (Oct 1 - Apr 20); never during the NHL playoffs.
            try:
                import ahl_system as _ahl
                _sy = getattr(getattr(self, "league", None), "season_year", None)
                _in_window = True
                try:
                    from datetime import date as _d
                    if _sy is not None:
                        _in_window = (_d(_sy, 10, 1) <= self.current_date
                                      <= _d(_sy + 1, 4, 20))
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                _bracket = getattr(getattr(self, "league", None),
                                   "playoff_bracket", None)
                _playoffs_live = bool(
                    _bracket is not None
                    and getattr(_bracket, "stanley_cup_champion", None) is None
                    and getattr(_bracket, "playoff_series", None))
                if _in_window and not _playoffs_live:
                    # D41 Phase 2: the AHL is a real scheduled league now. When
                    # a Phase 2 schedule is live for this season, per-player
                    # stat lines are logged per scheduled game (truthful GP --
                    # a player can never exceed his club's GP); the daily
                    # probability ledger then only covers farm lists with no
                    # AHL club. When it isn't (generation failure, <2 AHL
                    # clubs), keep the old daily ledger plus Phase 1's
                    # abstract standings day as the fallback.
                    try:
                        import ahl_league as _ahl2
                        if _ahl2.ahl_schedule_active(self.league):
                            _ahl2.simulate_ahl_scheduled_day(
                                self.league, self.current_date)
                            _ahl.simulate_ahl_day(self.league,
                                                  only_unscheduled=True)
                        else:
                            _ahl.simulate_ahl_day(self.league)
                            _ahl.simulate_ahl_standings_day(self.league)
                    except Exception:
                        try:
                            _ahl.simulate_ahl_standings_day(self.league)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Long-run bounds year-round (AHL window above is Oct-Apr;
            # Sep camp + July FA flood need enforcement too).
            try:
                import ahl_system as _ahl_bounds
                _ahl_bounds.enforce_long_run_bounds(self.league)
            except Exception as _be:
                print(f"long-run bounds failed (non-fatal): {_be}")
            # D41 Phase 2 backstop: the Calder Cup must fire even if the NHL
            # playoffs gate swallowed the last AHL-window day. Instant (a few
            # dozen ultra-fast games), once per season, never raises.
            try:
                import ahl_league as _ahl2b
                _ahl2b.maybe_run_calder_cup(self.league, self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # AHL UI story ecosystem: Calder Cup races, prospect watch,
            # Cinderella runs -- wired into the shared headline system.
            try:
                import ahl_narratives as _ahln
                _ahln.maybe_fire_ahl_narratives(self, self.league,
                                                self.current_date)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _process_todays_games(self, todays_games):
            """Process all games scheduled for today - OPTIMIZED"""
            user_team = getattr(self, 'user_team', None)

            # Quick user team games identification with optimized logic
            user_team_games = []
            other_games = []

            # Cache user team name for faster comparison
            user_team_name = user_team.team_name if user_team else None

            for game in todays_games:
                try:
                    # All games should now be in dictionary format due to standardization above
                    if isinstance(game, dict):
                        home_team = game.get('home_team')
                        away_team = game.get('away_team')
                    # Legacy tuple format handling (should be rare now)
                    elif isinstance(game, tuple) and len(game) >= 3:
                        game_date, home_team, away_team = game[:3]
                    else:
                        continue  # Skip unknown formats silently

                    # Optimized user team detection
                    is_user_team_game = False
                    if user_team_name and home_team and away_team:
                        # Fast string comparison first
                        if (hasattr(home_team, 'team_name') and home_team.team_name == user_team_name) or \
                           (hasattr(away_team, 'team_name') and away_team.team_name == user_team_name):
                            is_user_team_game = True
                        # Fallback to object comparison
                        elif home_team == user_team or away_team == user_team:
                            is_user_team_game = True

                    if is_user_team_game:
                        user_team_games.append(game)
                    else:
                        other_games.append(game)

                except (ValueError, AttributeError, TypeError) as e:
                    print(f"⚠️ Error processing game {game}: {e}")
                    continue

            # Process user team games individually with potential game viewer
            for game in user_team_games:
                try:
                    if isinstance(game, tuple) and len(game) >= 3:
                        game_date, home_team, away_team = game[0], game[1], game[2]
                    elif isinstance(game, dict) and all(key in game for key in ['date', 'home_team', 'away_team']):
                        game_date, home_team, away_team = game['date'], game['home_team'], game['away_team']
                        # Web visualizer already simmed this game: the result is
                        # recorded and stats are updated. Skip re-simming to avoid
                        # double-counting.
                        if game.get('watched'):
                            continue
                    else:
                        continue  # Skip malformed games silently
                except (IndexError, KeyError, ValueError):
                    continue  # Skip errors silently

                # Preseason exhibitions: quick-simmed quietly -- no viewer, no
                # team talk, no lore, no board/morale, no stats, no standings.
                is_preseason = isinstance(game, dict) and bool(game.get('preseason'))

                # How should this user game be presented? Quick sim, watch live,
                # or ask the GM each game day. Never ask during bulk sims.
                # When the game-day inbox bundle resolved the choice, its stored
                # answers (presser, team talk boost, watch/quick) are used --
                # no modal popups.
                settings = self.get_settings()
                mode = self._get_user_game_mode()
                _bundle_res = getattr(self, '_game_day_resolution', None)
                _bundle_active = (_bundle_res is not None
                                  and _bundle_res.get("date") == self.current_date)
                _bundle_instruction = None  # D1: only the bundle carries one
                if _bundle_active:
                    # Web UI (Batch A, 2026-10-05): a web-set resolution is
                    # consumed by the /watch page, never by the desktop Tk
                    # PBP viewer -- opening it server-side would hang the day
                    # advance on a window nobody can see. Degrade to quick sim;
                    # the bundle's talk boost and instruction still apply.
                    if _bundle_res.get("web"):
                        use_game_viewer = False
                    else:
                        use_game_viewer = bool(_bundle_res.get("watch"))
                    _bundle_talk_boost = float(_bundle_res.get("talk_boost", 1.0) or 1.0)
                    # D1: the user's explicit coach instruction from the bundle.
                    _bundle_instruction = _bundle_res.get("instruction")
                    self._game_day_resolution = None  # consume once
                elif getattr(self, '_bulk_simming', False):
                    use_game_viewer = False
                elif mode == 'watch':
                    use_game_viewer = True
                elif mode == 'ask':
                    # Hide the loading toast before the Watch/Quick choice:
                    # the sim is paused on the user now, and the toast must
                    # never cover or block the Game Day dialog (Muck
                    # 2026-10-02). Overlay-only -- the Continue button stays
                    # disabled until the day finishes.
                    try:
                        self._update_day_sim_overlay(False)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    use_game_viewer = self._ask_game_mode_dialog(home_team, away_team) == 'watch'
                    if not use_game_viewer:
                        # Quick Sim picked: re-show the toast for the rest of
                        # the day. (Watch Live opens the visualizer, which
                        # owns the UI from here.)
                        try:
                            self._update_day_sim_overlay(True, "Simulating games...")
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                else:
                    use_game_viewer = False
                if is_preseason:
                    # September hockey is never appointment viewing.
                    use_game_viewer = False

                # Legacy events: Winter Classic / Stadium Series. The stamp rides
                # on the schedule entry; read it before the sim branches so both
                # Watch Live and quick sim get the billing + crowd bump.
                _outdoor_info = None
                try:
                    import outdoor_games as _ogm
                    _outdoor_info = _ogm.outdoor_info_for(game)
                    if _outdoor_info is not None:
                        self._deliver_outdoor_pregame(_outdoor_info, home_team,
                                                     away_team)
                except Exception:
                    _outdoor_info = None

                if use_game_viewer:
                    # Modern visual play-by-play (rink + live player bubbles).
                    # Modal: returns the standard 6-tuple once watched to the end.
                    result = self._simulate_game_with_pbp_visual(
                        home_team, away_team, outdoor=_outdoor_info,
                        coach_instruction=_bundle_instruction)
                    winner, loser, scores, events, notable_events, sim_engine = result
                    # GameSim already updated player season stats itself; the
                    # event-based stat pass below must be skipped to avoid
                    # double counting.
                    stats_from_events = False
                    # Narrative: GameSim modeled incidents live; record the
                    # night's stories (hat tricks, shutouts, steals) -- the
                    # visualizer's story_worthy() never reached the ledger.
                    # (Quick-sim games get this via the call below with
                    # roll_incidents=True; one call per game only.)
                    try:
                        _nwent_ot = any(
                            isinstance(_e, dict) and _e.get('period', 0) > 3
                            for _e in (notable_events or []))
                        self._narrative_postgame(
                            sim_engine, home_team, away_team, scores,
                            went_ot=_nwent_ot, roll_incidents=False,
                            deliver_headlines=True, game_date=game_date)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                else:
                    # FM-style pre-match team talk (interactive, skipped in bulk sim)
                    opponent = away_team if home_team == self.user_team else home_team
                    if _bundle_active:
                        talk_boost = _bundle_talk_boost
                    elif is_preseason:
                        talk_boost = 1.0  # no dressing-room speeches in September
                    else:
                        talk_boost = self._career_team_talk(opponent)
                        if talk_boost is None:
                            # Save/load landed mid-talk (epoch guard): the
                            # pre-load day sim is stale. Abort this game --
                            # simulate_day bails before post-day processing
                            # touches orphaned objects. The parked talk
                            # survives in its session and re-presents on the
                            # next Continue.
                            self._abort_day_sim = True
                            return
                    # Adaptive Rivals: AI scouts the user (quick sim)
                    _qs_adapted = None
                    _qs_plan = []
                    try:
                        from adaptive_rivals import adapt_for_opponent
                        if opponent != self.user_team:
                            _qs_plan = adapt_for_opponent(
                                opponent, self.user_team,
                                getattr(self, 'game_results', []))
                            _qs_adapted = opponent
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # Standard full simulation for user games
                    # Standard full simulation for user games
                    # Narrative ledger: grudge-week presentation. (Skipped for
                    # preseason -- exhibitions build no lore.)
                    if not is_preseason:
                        # Narrative ledger: grudge-week presentation. One dict lookup
                        # per game; the inbox card only fires for the user's games or
                        # genuine league-wide feuds (weight >= 60) so it never spams.
                        try:
                            from narrative_ledger import (get_ledger, interpret,
                                                          incident_short)
                            from headlines import deliver_spec as _deliver_spec
                            _led = get_ledger(self)
                            _cand = _led.callback_candidate(home_team.team_name,
                                                            away_team.team_name)
                            if _cand is not None:
                                _uname = getattr(getattr(self, "user_team", None),
                                                 "team_name", "")
                                _uinvolved = _uname in (home_team.team_name,
                                                        away_team.team_name)
                                if _uinvolved or _cand.get("weight", 0) >= 60:
                                    _facts = _cand.get("facts") or {}
                                    _home = home_team.team_name
                                    _spec = {
                                        "kind": "grudge_callback",
                                        "home": _home,
                                        "away": away_team.team_name,
                                        "short": incident_short(_facts),
                                        "first_meeting": not _cand.get("ref_count"),
                                        "room_line":
                                            interpret(_cand, "room", _home) or "",
                                        "fans_line":
                                            interpret(_cand, "fans", _home) or "",
                                        "media_line":
                                            interpret(_cand, "media", _home) or "",
                                        "league_line":
                                            interpret(_cand, "league", _home) or "",
                                        "involved": (home_team.team_name,
                                                     away_team.team_name),
                                    }
                                    if _deliver_spec(self, _spec):
                                        _led.mark_referenced(_cand["id"])
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        self._grudge_week_market(game_date, home_team, away_team)
                    # Unified engine 2026-10-04: GameSim replaces AdvancedGameSim
                    from simulation import GameSim
                    sim_engine = GameSim(
                        home_team, away_team,
                        atmosphere=_pregame_atmosphere(
                            home_team, away_team,
                            league=getattr(self, "league", None),
                            milestone_home=home_team.team_name in
                            getattr(self, "_milestone_watch_teams", set()),
                            ceremony=bool(getattr(home_team, "_pending_ceremony",
                                                  None)),
                            outdoor=_outdoor_info is not None),
                        league=getattr(self, "league", None),
                        # High-fidelity (2026-10-04): user's team games sim at
                        # 1-second ticks (visualizer fidelity). Other games use
                        # coarse ticks for speed. Same engine, same outcomes.
                        # Perf: 1s ticks + position snapshots are
                        # visualizer fidelity. In bulk/headless sims
                        # nobody watches, so coarse ticks (same event
                        # cadence by design) -- spatial stays
                        # authoritative when watched/interactive.
                        high_fidelity=bool(
                            (getattr(home_team, "is_user_team", False) or
                             getattr(away_team, "is_user_team", False))
                            and not getattr(self, "_bulk_simming", False)
                            and not getattr(self, "_headless_sim", False)),
                        preseason=is_preseason)
                    if talk_boost != 1.0 and self.user_team is not None:
                        sim_engine.set_team_talk_boost(self.user_team.team_name, talk_boost)
                    # Perf (2026-10-07): suppress position snapshots for
                    # non-high-fidelity sims (no visualizer consumer).
                    if not sim_engine.high_fidelity:
                        sim_engine._suppress_skate = True
                    # D1: the user's explicit coach instruction from the
                    # game-day bundle -- uniform channel, inert on the quick
                    # path (no hit classifier), but accepted for parity.
                    # "none" is the explicit no-instruction call: nothing to set.
                    if (_bundle_instruction and _bundle_instruction != "none"
                            and self.user_team is not None):
                        try:
                            sim_engine.set_coach_instruction(
                                self.user_team.team_name, _bundle_instruction)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # Pregame ceremony (if one is queued): electric building via
                    # the atmosphere flag above, plus the room's one-game bump.
                    try:
                        import immortality as _im2
                        _im2.consume_ceremony(self, home_team, sim_engine)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    winner, loser, scores, events, notable_events = sim_engine.run()
                    # Career service time (waiver-exemption input). Preseason
                    # exhibitions don't count toward the 160-game threshold.
                    try:
                        self._credit_nhl_games_played(home_team, away_team,
                                                      preseason=is_preseason)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # Narrative: the quick-sim never modeled fights/brawls, so
                    # roll them post-game through the shared incident module
                    # (same dice GameSim uses live); record the night's stories
                    # for both engines. Headlines for the user's game only.
                    # Skipped for preseason -- exhibitions build no lore.
                    if not is_preseason:
                        try:
                            _nwent_ot = any(
                                isinstance(_e, dict) and _e.get('period', 0) > 3
                                for _e in (notable_events or []))
                            _nshootout = any(
                                isinstance(_e, dict) and _e.get('event') == 'Shootout Goal'
                                for _e in (notable_events or []))
                            self._narrative_postgame(
                                sim_engine, home_team, away_team, scores,
                                went_ot=_nwent_ot, shootout=_nshootout,
                                roll_incidents=True, deliver_headlines=True,
                                game_date=game_date)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # Revert AI tactics + file tactical intel on the user's systems
                    if _qs_adapted is not None:
                        try:
                            from adaptive_rivals import revert_adaptation
                            revert_adaptation(_qs_adapted, _qs_plan)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        try:
                            import tactics as _tx
                            _uname = self.user_team.team_name
                            _user_home = home_team == self.user_team
                            _ugoals = scores[0] if _user_home else scores[1]
                            _agoals = scores[1] if _user_home else scores[0]
                            _ushots = sum(
                                _ps.get('shots', 0)
                                for _ps in (sim_engine.stats.get(_uname, {})
                                            or {}).values()
                                if isinstance(_ps, dict))
                            _tx.record_tactical_intel(_qs_adapted, self.user_team,
                                                      _ugoals, _agoals,
                                                      _ushots or None, None)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # S2-1: GameSim already wrote/flushed season stats
                    # live (GP/hits/goalie/...); the event pass would
                    # double-count (GP 38->79). Preseason: GameSim
                    # restored the sheets, and nobody's stats count.
                    stats_from_events = False

                # Update league standings and store game result for user team games
                # (preseason: stored for viewing, standings untouched).
                self._process_single_game_result(game_date, home_team, away_team, winner, loser, scores, events, notable_events, sim_engine,
                                                 stats_from_events=stats_from_events,
                                                 preseason=is_preseason)
                # Lore: deliver headlines from the watched game (line brawl, ...).
                # Preseason: no lore, no media circus, no board/morale fallout.
                if not is_preseason:
                    try:
                        import headlines
                        headlines.drain_sim_headlines(self, sim_engine)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Legacy events: permanent season memory for outdoor games.
                if locals().get("_outdoor_info") is not None:
                    try:
                        import outdoor_games as _ogr
                        _ogr.record_outdoor_result(self, _outdoor_info,
                                                   scores[0], scores[1])
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Media engine: post-game interviews, narratives, fines, beefs.
                # (Not for preseason -- September hockey gets box scores only.)
                # went_ot is computed up here (it used to be read before
                # assignment and only survived inside the try/except).
                went_ot = len([e for e in (notable_events or []) if isinstance(e, dict) and e.get('period', 0) > 3]) > 0
                if not is_preseason:
                    try:
                        import media_engine
                        _mev = media_engine.cover_game(
                            getattr(self, 'league', None), home_team, away_team,
                            winner, loser, scores, went_ot, game_date,
                            # R13: _process_single_game_result (above) already
                            # recorded tonight in team.recent_results.
                            tonight_recorded=True)
                        media_engine.route_events(self, _mev, game_date)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # FM-style: board, profile, morale, post-match presser.
                # (Not for preseason -- the board doesn't judge exhibitions.)
                if not is_preseason:
                    self._career_after_user_game(winner, loser, scores, home_team, away_team, went_ot, sim_engine)

            # Process other games using batch processing
            if other_games:
                self._simulate_games_batch(other_games)

    def _rivalry_pregame(self, todays_games):
            """Pregame rivalry hype for the user's games.

            Narrative ignition (Muck 2026-10-02): rivalry heat was visible in the
            calendar but never reached the user before puck drop. Now high-heat
            rivalry games involving the user's team get a pregame headline.
            Never raises.
            """
            try:
                from narrative_ledger import matchup_narrative as _mn
                from headlines import deliver_spec as _deliver_spec
                user_team = getattr(self, "user_team", None)
                if user_team is None:
                    return
                user_name = getattr(user_team, "team_name", "")
                league = getattr(self, "league", None)
                for game in todays_games or []:
                    try:
                        if isinstance(game, dict):
                            home, away = game.get("home_team"), game.get("away_team")
                        else:
                            home, away = game[1], game[2]
                        hn = getattr(home, "team_name", "")
                        an = getattr(away, "team_name", "")
                        if user_name not in (hn, an):
                            continue
                        narr = _mn(home, away, league=league) or {}
                        heat = float(narr.get("rivalry_heat", 0) or 0)
                        # League-memory callback (lane4): revenge /
                        # fleecing / blowout / dirty-hit history vs
                        # tonight's opponent reaches the inbox even
                        # when narrative heat is under the hype line
                        # -- before, callback_lines surfaced only in
                        # trade talking points. Deduped per date+pair
                        # so repeat day-processing cannot re-send or
                        # inflate the surfacing counter.
                        _seen = getattr(self, "_memory_pregame_seen",
                                        None)
                        if _seen is None:
                            _seen = self._memory_pregame_seen = set()
                        _key = (str(getattr(self, "current_date", "")),
                                hn, an)
                        if _key in _seen:
                            continue
                        _lines = []
                        try:
                            import revolutionary_systems as _rev_mem
                            _lines = _rev_mem.memory_callback_lines(
                                league, home, away,
                                season=getattr(league, "season_year",
                                               None),
                                audience="media", limit=1)
                        except Exception:
                            _lines = []
                        if heat < 50 and not _lines:
                            continue
                        _seen.add(_key)
                        if len(_seen) > 512:
                            _seen.clear()
                            _seen.add(_key)
                        tags = narr.get("hype_tags", []) or []
                        tag_str = f" ({', '.join(tags)})" if tags else ""
                        _text = (f"Bad blood tonight: {an} at {hn}. "
                                 f"The rivalry is at a boil{tag_str}.")
                        if _lines:
                            _text += f" {_lines[0]}"
                        _deliver_spec(self, {
                            "kind": "rivalry_pregame",
                            "text": _text,
                            "home": hn, "away": an,
                            "involved": (hn, an),
                        })
                    except Exception:
                        continue
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _simulate_playoff_day(self):
            """Advance one playoff day through the date-driven path.

            Sims today's scheduled playoff games via the bracket
            (exactly-once: entries the bracket controls already played are
            skipped), advances finished rounds, and crowns the champion.
            No regular-season machinery (maintenance, AI decisions, the
            game-day bundle) runs during the tournament -- the bracket owns
            those weeks, and both playoff paths stay equivalent.
            """
            try:
                self._set_continue_feedback(True, "Simulating playoff games...")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                league = getattr(self, 'league', None)
                bracket = getattr(league, 'playoff_bracket', None)
                if bracket is None:
                    return
                # Restored brackets lose their app pointer on save/load --
                # re-point it so stars/ledger read the right date.
                if getattr(bracket, 'app', None) is None:
                    try:
                        bracket.app = self
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                today = getattr(self, 'current_date', None)
                # Normalize today to a date for comparison (save/load can leave
                # datetime vs date mismatches that silently skip all games).
                try:
                    from datetime import date as _date, datetime as _dt
                    if isinstance(today, _dt):
                        today = today.date()
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                _po_played = set()
                _po_entries_today = 0
                for entry in list(getattr(league, 'schedule', None) or []):
                    if not isinstance(entry, dict) or not entry.get('playoff'):
                        continue
                    try:
                        _ed = entry.get('date')
                        if isinstance(_ed, _dt):
                            _ed = _ed.date()
                        # String fallback: parse ISO format.
                        if isinstance(_ed, str):
                            try:
                                _ed = _dt.fromisoformat(_ed).date()
                            except Exception:
                                continue
                        if _ed != today:
                            continue
                    except Exception:
                        continue
                    _po_entries_today += 1
                    try:
                        if bracket.try_play_scheduled_game(
                                entry.get('series_id'),
                                entry.get('series_game')):
                            _po_played.add(entry.get('home_team'))
                            _po_played.add(entry.get('away_team'))
                    except Exception:
                        continue
                # Injury recovery / suspension service: played teams
                # already ticked inside simulate_playoff_game (once per
                # game, every path -- bracket controls included), so
                # ticking _po_played here would double-count. Only a
                # TRUE off-day (no playoff entries dated today) ticks
                # everyone (None), as before. Entries dated today that
                # the bracket controls already played ticked at play
                # time and must not tick again here.
                try:
                    if _po_entries_today == 0:
                        self._process_injury_recovery(None)
                        self._process_suspension_service(None)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # A finished round publishes the next one (dynamic start:
                # REST_DAYS after the last completed series). Idempotent --
                # safe if the bracket window already advanced it. Only try
                # when every series in the current round is actually done,
                # so incomplete days stay quiet.
                try:
                    _cur = getattr(bracket, 'current_round', '')
                    _series = (getattr(bracket, 'playoff_series', {})
                               or {}).get(_cur) or []
                    if _series and all(
                            getattr(s, 'is_complete', False) for s in _series):
                        bracket.advance_to_next_round(_cur)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Champion crowned -> Cup recap, then the offseason. The Cup
                # is never skipped: no offseason before a champion.
                if getattr(bracket, 'stanley_cup_champion', None) is not None:
                    try:
                        self._maybe_send_cup_recap()
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    try:
                        self._start_offseason()
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    return
                try:
                    self.current_date += timedelta(days=1)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    self.game_manager.current_date = self.current_date
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Narrative ignition (Muck 2026-10-02): deliver the day's
                # "Around the League" digest -- the top AI-game stories the
                # user didn't see live.
                try:
                    import league_digest as _ld
                    _ld.deliver_digest(self)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    if hasattr(self, 'dashboard') and hasattr(
                            self.dashboard, 'refresh_dashboard'):
                        self.dashboard.refresh_dashboard()
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    self.after_idle(self.update_all_views)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            finally:
                try:
                    self._set_continue_feedback(False)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

    def _trim_history_logs(self):
            """Bound game_results/news_log so saves and scans stay O(season)."""
            try:
                _cut = len(self.game_results) - self.RESULTS_DETAIL_KEEP
                for _r in self.game_results[:max(0, _cut)]:
                    if isinstance(_r, dict):
                        # Dec24 perf lane: the old key list
                        # (events/pbp_events/shift_chart/...) never
                        # matched real result dicts, so heavy detail
                        # was retained forever -- save +3.4MB/season
                        # and the RSS slope. Strip the actual keys.
                        for _k in ("game_stats", "event_log",
                                   "player_toi", "player_fatigue",
                                   "lines", "player_ratings",
                                   "notable_events", "events",
                                   "pbp_events", "shift_chart",
                                   "shot_map", "detail"):
                            _r.pop(_k, None)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if len(self.game_results) > \
                    self.RESULTS_HISTORY_CAP + self.RESULTS_TRIM_BATCH:
                # Trim straight to the cap (not one batch): a loaded
                # save can arrive thousands over the tightened cap.
                del self.game_results[:len(self.game_results)
                                      - self.RESULTS_HISTORY_CAP]
                self._rebuild_result_index()
            if len(self.news_log) > self.NEWS_HISTORY_CAP + self.NEWS_TRIM_BATCH:
                del self.news_log[:self.NEWS_TRIM_BATCH]
            self._monthly_retention_prune()

    def _monthly_retention_prune(self):
        """Once per game-month: bound the pools that otherwise only
        prune at July rollover (P8 REPORT2: FA pool 1,200 -> ~1,510
        in-season, practice histories never pruned). Called from
        _trim_history_logs, which both manual advance and bulk sim
        run daily; the month stamp makes it monthly. Never raises,
        never touches rosters/AHL/prospects (rollover-only bounds)."""
        try:
            _d = getattr(self, "current_date", None)
            _stamp = (getattr(_d, "year", None), getattr(_d, "month", None))
            if None in _stamp or getattr(
                    self, "_retention_prune_stamp", None) == _stamp:
                return
            self._retention_prune_stamp = _stamp
            _lg = getattr(self, "league", None)
            if _lg is None:
                return
            try:
                import ahl_league as _ahl
                _ahl.prune_fa_pool(_lg)
                _ahl.prune_staff_pool(_lg)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                import enhanced_practice_system as _eps
                if _eps._SHARED_PLAYER_HISTORIES:
                    _live = set()
                    for _t in (getattr(_lg, "teams", None) or []):
                        for _b in ("roster", "ahl_roster", "prospects"):
                            for _p in (getattr(_t, _b, None) or []):
                                _live.add(getattr(_p, "id", None))
                    for _lst in ("free_agents", "draft_prospects",
                                 "undrafted_pool"):
                        for _p in (getattr(_lg, _lst, None) or []):
                            _live.add(getattr(_p, "id", None))
                    _live.discard(None)
                    _eps.prune_practice_histories(_live)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Lane B RSS caps: bound append-only logs that have no
            # almanac/record reader (see constants). Almanac state
            # (league_history, retired_players, player season_history,
            # narrative ledger) is deliberately NOT touched.
            try:
                for _t in (getattr(_lg, "teams", None) or []):
                    _dr = getattr(_t, "dressing_room", None)
                    if not isinstance(_dr, dict):
                        continue
                    _ph = _dr.get("practice_history")
                    if isinstance(_ph, list) and \
                            len(_ph) > self.PRACTICE_HISTORY_KEEP:
                        del _ph[:-self.PRACTICE_HISTORY_KEEP]
                    _arr = _dr.get("arrivals")
                    if isinstance(_arr, dict) and _arr:
                        _ids = set()
                        for _b in ("roster", "ahl_roster", "prospects"):
                            for _p in (getattr(_t, _b, None) or []):
                                _ids.add(getattr(_p, "id", None))
                                _ids.add(str(getattr(_p, "id", "")))
                        for _pid in [k for k in _arr if k not in _ids]:
                            del _arr[_pid]
                _mkt = getattr(_lg, "trade_market", None)
                if isinstance(_mkt, dict):
                    _lst = _mkt.get("listings")
                    if isinstance(_lst, list) and _lst:
                        _closed = [li for li in _lst
                                   if not (isinstance(li, dict)
                                           and li.get("status") == "open")]
                        if len(_closed) > self.CLOSED_LISTINGS_KEEP:
                            _drop = {id(li) for li in
                                     _closed[:-self.CLOSED_LISTINGS_KEEP]}
                            _mkt["listings"] = [li for li in _lst
                                                if id(li) not in _drop]
                    _led = _mkt.get("trade_ledger")
                    _sy = getattr(_lg, "season_year", None)
                    if isinstance(_led, list) and _led and _sy is not None:
                        _mkt["trade_ledger"] = [
                            e for e in _led
                            if isinstance(e, dict)
                            and int(e.get("season", -1)) >= int(_sy)]
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            release_allocator_memory()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _playoffs_in_progress(self) -> bool:
        """True while a generated bracket is alive and uncrowned.

        The regular season is complete AND league.playoff_bracket holds
        a real (non-projection) bracket with no champion yet. Mid-season
        projections never reach league.playoff_bracket, and the
        season-complete check excludes them anyway.

        SAVE/LOAD ROBUSTNESS (Chris 2026-10-04, priority): after restoring
        a mid-playoff save, the season-complete check can fail (standings
        wiped, game-count mismatch) even though a live bracket exists. If
        the bracket is real, uncrowned, and has actual series in it, the
        playoffs are in progress -- period. This prevents the 420-day
        limbo where the date advances with no games simmed and no champion.
        """
        try:
            league = getattr(self, 'league', None)
            bracket = getattr(league, 'playoff_bracket', None)
            if bracket is None \
                    or bool(getattr(bracket, 'is_projection', False)):
                return False
            if getattr(bracket, 'stanley_cup_champion', None) is not None:
                return False
            # A live bracket with real series = playoffs in progress,
            # even if the season-complete check fails post-restore.
            try:
                _series = getattr(bracket, 'playoff_series', None) or {}
                _has_series = any(
                    _series.get(r) for r in (
                        'wild_card', 'division_semifinals', 'division_finals',
                        'conference_finals', 'stanley_cup_final'))
                if _has_series:
                    return True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Fallback: the original season-complete gate.
            if not self._check_season_complete():
                return False
            return True
        except Exception:
            return False

    def _handle_season_end_reentry(self, season_year):
        """Season-end re-entry: the once-per-season guard already fired
        this season year. Re-present the playoffs-mode choice card or
        drive the playoff bracket (headless / bulk-sim paths), mirroring
        the first-entry flow.
        
        Extracted from end_of_season (R21 god-object split);
        behavior is intentionally unchanged."""
        if self._playoffs_complete():
            self._start_offseason()
        elif getattr(self, '_headless_sim', False) and not getattr(
                self, '_bulk_simming', False):
            # Headless re-entry (Bot 1 Finding 2): the first-entry path
            # parks the playoffs_mode card for a real user to answer,
            # but a headless sim has no user -- re-presenting the card
            # just re-parks it and the day never advances (11-day
            # silent freeze). Drive the bracket to completion instead,
            # mirroring the bulk-sim path, then roll to the offseason.
            try:
                self._simulate_playoffs_headless()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                self._maybe_send_cup_recap()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if self._playoffs_complete():
                self._start_offseason()
            else:
                try:
                    self.add_news(
                        "Playoff bracket could not complete headless; "
                        "day advance gated until resolved.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        elif getattr(self, '_bulk_simming', False):
            # Bulk sim: drive the bracket to completion automatically.
            self.open_playoffs_window()
            w = (getattr(self, 'open_windows', None) or {}).get('playoffs')
            try:
                if w is not None and w.winfo_exists():
                    if not getattr(w, 'playoff_bracket', None):
                        w._generate_bracket()
                    w._simulate_all_playoffs()
                else:
                    # No GUI window (headless bulk sim): drive the
                    # bracket directly. Added 2026-10-01 (playthrough
                    # B2): without this the try block silently skipped,
                    # _playoffs_complete() stayed False, and the season
                    # stalled forever. Mirrors
                    # PlayoffView._generate_bracket (league-attached
                    # bracket) + the headless _run_games loop.
                    self._simulate_playoffs_headless()
                # Cup decided in bulk: send the awarding recap now.
                try:
                    self._maybe_send_cup_recap()
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if self._playoffs_complete():
                self._start_offseason()
        else:
            # Re-entry with the choice deferred: re-present the card
            # rather than opening the bracket (the user never chose).
            # Playoffs actually in progress: focus the bracket.
            _parked = False
            try:
                _sess = (getattr(self, "pending_sessions", None) or {}).get(
                    "playoffs_mode") or {}
                _dlg = (_sess.get("dialogs") or {}).get(
                    "playoffs_mode_card") or {}
                _parked = bool(_dlg.get("parked")) and not _dlg.get(
                    "answered")
            except Exception:
                _parked = False
            if _parked:
                try:
                    represent_dialog = importlib.import_module("popup_system").represent_dialog
                    represent_dialog("playoffs_mode", "playoffs_mode_card",
                                     parent=self)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            elif getattr(self, '_playoffs_mode_deferred_year',
                         None) == season_year:
                # Native-UI defer (Dev 2): the user dismissed the
                # synchronous choice dialog. Re-ask now rather than
                # opening the bracket unanswered -- mirrors the Tk
                # _parked re-present path above.
                try:
                    self._playoffs_mode_deferred_year = None
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                _interactive = self._ask_playoffs_mode_dialog()
                if _interactive is None:
                    try:
                        self._playoffs_mode_deferred_year = season_year
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                else:
                    _playoffs_mode_answer(
                        "playoffs_mode", "playoffs_mode_card",
                        bool(_interactive), season_year=season_year)
            else:
                self.open_playoffs_window()
        return


    def end_of_season(self):
        """Handle end of regular season with awards and transition options."""
        # SLATE GUARANTEE, Part 2 (2026-10-02, BUG-003/004/005): audit the
        # season slate BEFORE anything else -- before the once-per-season
        # guard below. If any NHL club is short of its scheduled games the
        # handler stops loudly (raise in headless/bulk, day-blocker in GUI)
        # and we bail here, so a short season can never slide silently into
        # awards, playoffs or the offseason.
        _slate_short = self._audit_season_slate()
        if _slate_short:
            self._handle_slate_shortfall(_slate_short)
            return
        # Guard: the season-end flow must only fire ONCE per season. Without
        # this, every Continue press after the playoffs start re-shows the
        # season summary / playoff prompt, and there is no path from a
        # completed playoff bracket to the offseason (soft-lock).
        season_year = getattr(getattr(self, 'league', None), 'season_year', None)
        if getattr(self, '_season_end_handled_year', None) == season_year:
            self._handle_season_end_reentry(season_year)
            return
        self._season_end_handled_year = season_year

        # Vezina GM vote first: 31 AI GMs + the human ballot decide it
        # before anything banks awards off the model ranking.
        try:
            self._conduct_vezina_vote()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Bank regular-season reputations before anything else touches stats.
        # (Has its own once-per-season guard; safe under the re-entry guard above.)
        # Never raises -- a reputation failure must not stall the season-end
        # transition (the day loop aborts without advancing the date).
        try:
            self._update_player_reputations()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Wave B D48: season-end respect decay -- a season's dealings fade
        # toward each GM's stature-derived baseline (goodwill k=0.25,
        # forgiveness k=0.10). Fires once per season, under the guard above.
        try:
            import reputation_system as _rs
            _rs.decay_gm_respect(getattr(self, "league", None))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Show season summary first (skip the modal dialog when bulk simming)
        if not getattr(self, '_bulk_simming', False):
            self._show_season_summary()

        # Draft state is per-year on the league (draft_held_years); nothing to reset.

        # Check if playoffs should start
        # Headless detection: if running without UI, auto quick-sim
        # (prevents soft-lock when dialog can't be answered)
        _is_headless = getattr(self, '_headless_sim', False)
        if getattr(self, '_bulk_simming', False):
            result = True  # bulk sims auto-start playoffs, matching test behavior
        elif _is_headless:
            result = False  # headless: auto quick-sim, don't wait for dialog
        else:
            # Gating T2-Phase 3: non-modal choice card. Yes opens the
            # bracket; No quick-sims headless. Dismiss = defer (the card
            # is re-presented if end_of_season is re-entered; the
            # _season_end_handled_year guard keeps it honest).
            _pm_ask_card = importlib.import_module("popup_system").ask_card
            _set_playoffs_mode_app(self)

            def _pm_on_answer(_ans, _self=self):
                _playoffs_mode_answer(
                    "playoffs_mode", "playoffs_mode_card", bool(_ans),
                    season_year=season_year)

            _pm_ask_card(
                self, "Playoffs",
                "Play through the Stanley Cup Playoffs?\n\n"
                "Play Interactive: open the bracket and sim it yourself.\n"
                "Quick-Sim: the tournament is decided instantly and the "
                "season rolls to the offseason.",
                [("Play Interactive", True, "primary"),
                 ("Quick-Sim", False, "secondary")],
                on_answer=_pm_on_answer,
                session_id="playoffs_mode", dialog_id="playoffs_mode_card",
                resolver="playoffs_mode_answer",
                resolver_args={"season_year": str(season_year)})

            # SEASON SOFT-LOCK FIX (2026-10-07): ask_card fails closed when
            # there is no PopupManager -- it writes no session and no answer
            # can ever arrive. The native UI has no PopupManager, so the old
            # unconditional `return` below parked the season here forever:
            # no bracket, no champion, no offseason, and the Continue loop
            # never advanced (total silence for the user). If the card never
            # posted, ask the UI synchronously instead and apply the answer
            # immediately -- the season always crowns a champion and moves
            # on. UIs with a working card backend (Tk) keep their non-modal
            # defer/re-present flow untouched.
            _card_posted = False
            try:
                _sess = (getattr(self, "pending_sessions", None) or {}).get(
                    "playoffs_mode") or {}
                _card_posted = bool(
                    (_sess.get("dialogs") or {}).get("playoffs_mode_card"))
            except Exception:
                _card_posted = False
            if not _card_posted:
                _interactive = self._ask_playoffs_mode_dialog()
                if _interactive is None:
                    # Dismissed: park the deferral (Dev 2). The next
                    # Continue re-asks instead of answering for the user --
                    # dismissing the choice must never auto quick-sim the
                    # season away. The re-entry branch below picks this up.
                    try:
                        self._playoffs_mode_deferred_year = season_year
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                else:
                    _playoffs_mode_answer(
                        "playoffs_mode", "playoffs_mode_card",
                        bool(_interactive), season_year=season_year)
            return

        if result:
            self.open_playoffs_window()
        else:
            # Declined the interactive bracket (headless first entry):
            # the tournament still happens -- decide it with the
            # hardened headless sim, then roll to the offseason only if
            # a champion was crowned (the gate lives inside
            # _quick_sim_playoffs_to_offseason; on failure the season
            # parks loudly instead of starting a blank-champion
            # offseason).
            self._quick_sim_playoffs_to_offseason()

    def _ask_game_mode_dialog(self, home_team, away_team):
        """Pre-game modal: Quick Sim or Watch Live? Returns 'quick'/'watch'.

        UI-agnostic: asks via _ui_notify, defaults to 'quick' headless.
        UI subclasses override with a real dialog.
        """
        result = self._ui_notify("ask_game_mode", home_team, away_team)
        if isinstance(result, str) and result in ('quick', 'watch'):
            return result
        return 'quick'

    def _ask_playoffs_mode_dialog(self):
        """Season-end modal: interactive playoffs or quick-sim?

        UI-agnostic: asks via _ui_notify("ask_playoffs_mode"); UI subclasses
        implement it with a real modal dialog returning True (interactive),
        False (quick-sim), or "defer" (user dismissed -- re-ask on the next
        Continue, matching the Tk card's dismiss=defer semantics).

        Returns True / False / None (deferred). Defaults to False
        (quick-sim) when the UI has no dialog at all -- the tournament is
        still generated and decided, so the season can never park waiting
        on a dialog that cannot render. A real "defer" answer is honored
        (None), never silently converted to quick-sim: dismissing must not
        accidentally throw away the interactive choice.
        """
        result = self._ui_notify("ask_playoffs_mode")
        if isinstance(result, bool):
            return result
        if isinstance(result, str) and result.strip().lower() == "defer":
            return None
        return False


    def _cap_compliance_blocker(self):
            """Return a blocker dict if the NHL roster exceeds the salary cap.

            Uses the central cap accounting (roster salaries + all dead-cap
            penalties), so the blocker agrees with trade validation and the
            cap UI -- AI and user see identical numbers.

            Wave B D45 (waiver-aware): players on the wire count their FULL
            hit in the accounting (real NHL -- the shed is gone), but an
            in-flight corrective waive is not a day-advance hard block. When
            the overage resolves once the wire clears (burial rule), the
            blocker stands down; the wire clock is doing its job.
            """
            team = getattr(self, 'user_team', None)
            if team is None:
                return None
            try:
                from salary_cap_system import cap_breakdown, compliance_charge
                bd = cap_breakdown(team, current_date=getattr(self, 'current_date', None))
            except Exception:
                return None
            # R1 (roster limits): the league exception -- emergency fill-ins are
            # cap-exempt at the day gate (summonable even over the cap, per
            # Chris's deadlock ruling). Subtract their charge before judging
            # compliance; zero when no fillers are on the roster.
            try:
                import roster_limits as _rl
                _filler_charge = int(_rl.emergency_filler_charge(team) or 0)
            except Exception:
                _filler_charge = 0
            if not bd["over_cap"]:
                return None
            # Summer rule: Jul 1-Sep 30 the applicable ceiling is
            # cap+10% (signing_fits/AI/UI agree); over the hard cap but
            # under the summer ceiling is legal until Oct 1.
            if not bd.get("over_applicable_ceiling", True):
                return None
            # Host ruling: an unexpired exempt_until ruling for this
            # club stands the gate down (host_rulings.py) -- the host
            # decided, the gate obeys; no ruling, no exemption.
            try:
                import host_rulings as _hr
                if _hr.ruling_active(
                        getattr(self, 'league', None),
                        getattr(team, 'team_name', ''), 'cap',
                        getattr(self, 'current_date', None)):
                    return None
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                # Pending wire resolves it -- not a hard block. The filler
                # charge is excluded first (the league exception: emergency
                # fill-ins are cap-exempt at the day gate). LTIR relief raises
                # the effective ceiling (ir_system.py) -- a team using LTIR
                # space is compliant by design.
                _ltir_relief = 0
                try:
                    import ir_system as _irs
                    _ltir_relief = int(_irs.ltir_relief(team) or 0)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if (int(compliance_charge(team)) - _filler_charge
                        <= int(bd.get("summer_ceiling", bd["cap"]))
                        + _ltir_relief):
                    return None
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            over = -bd["space"]
            detail = (f"Cap charge ${bd['total']/1e6:.2f}M is ${over/1e6:.2f}M over "
                      f"the ${bd['cap']/1e6:.2f}M cap "
                      f"(roster ${bd['roster']/1e6:.2f}M")
            if bd["dead_cap"]:
                detail += f" + dead cap ${bd['dead_cap']/1e6:.2f}M"
            detail += "). Shed salary via trade, waivers, or demotion before advancing."
            # 2026-10-01 (Sim A S5 debug): expired contracts still count until the
            # GM acts, so a "phantom" overage is often unsigned players, not real
            # payroll. Point the GM at the actual fix instead of just shedding.
            try:
                _unsigned_n = sum(
                    1 for _p in (getattr(team, "roster", None) or [])
                    if getattr(getattr(_p, "contract", None),
                               "years_remaining", 1) == 0)
            except Exception:
                _unsigned_n = 0
            if _unsigned_n:
                detail += (f" {_unsigned_n} unsigned player(s) (expired contracts) "
                           f"still count against the cap -- re-sign them or move "
                           f"them on first.")
            return {
                'id': 'salary_cap',
                'title': 'Roster exceeds salary cap',
                'detail': detail,
                # UI-agnostic action: native UI resolves 'action_id' to the
                # trades screen; the old ('Open Trade Center',
                # self.open_trade_window) tuple died with an AttributeError
                # at construction (Tkinter-only method never ported), which
                # get_continue_state's broad except swallowed -- the blocker
                # silently vanished.
                'action_id': 'trade',
                'action_label': 'Open Trade Center',
                'auto_action': ('Auto-shed salary (waiver-safe)',
                                lambda: self._auto_fix_cap(team, over)),
            }

    def _ltir_compliance_blocker(self):
        """R6: a healed player cannot remain on LTIR with relief intact.

        CBA: once healthy, the player must come off LTIR -- the club must
        be compliant under cap + remaining pool after his relief is
        removed. Mirrors _cap_compliance_blocker (user club only; AI clubs
        are handled by ir_system.ai_manage_ir's scripted compliance).

        Healed players the club can ALREADY afford are returned
        automatically first (idempotent repair, like the captaincy
        auto-fix in get_continue_state): the blocker only names players
        whose return genuinely needs cap room the club does not have.
        The auto_action runs the same scripted compliance the headless
        sim uses (auto-shed lowest-value movable salary, never risking
        valuable players on waivers), then re-verifies against this
        blocker. Never raises.
        """
        team = getattr(self, 'user_team', None)
        if team is None:
            return None
        try:
            import ir_system as _irs
            # Auto-return healed players the club can already afford.
            # (Side effect inside the blocker check is deliberate: a day
            # advance may never leave a healthy player parked on LTIR, and
            # this is the gate that enforces it.)
            for _p in _irs.ltir_players(team):
                try:
                    if bool(getattr(_p, "is_injured", False)):
                        continue
                    _ok, _ = _irs.can_activate_from_ltir(team, _p)
                    if not _ok:
                        continue
                    _done, _ = _irs.activate_player(
                        team, _p, getattr(self, 'current_date', None))
                    if _done and hasattr(self, 'news_log'):
                        self.news_log.append({
                            'date': self.current_date,
                            'story': (
                                f"📋 {getattr(_p, 'first_name', '')} "
                                f"{getattr(_p, 'last_name', '')} activated "
                                f"from LTIR (cap room available).")})
                except Exception:
                    continue
            # Healed IR auto-return (seed202): activation was only
            # attempted at the heal moment; a player still inside the
            # 7-day minimum then stayed parked on IR for seasons
            # (Toronto: 10 healed IR, stars included, dressable pool
            # pinned at exactly 18+2, which also strangled every
            # demotion-based cap shed). Re-check daily at the gate,
            # best-first, only while a 23-man spot is open -- cap is
            # unchanged (IR already counts), lineup scrub then dresses
            # the returnees instead of unavailable-slot ghosts.
            try:
                import roster_limits as _rl_ir
                _healed_ir = [q for q in _irs.ir_players(team)
                              if not bool(getattr(q, "is_injured", False))]
                def _ovr_ir(q):
                    try:
                        return float(q.overall_rating() or 0)
                    except Exception:
                        return 0.0
                _healed_ir.sort(key=_ovr_ir, reverse=True)
                for _q in _healed_ir:
                    if _rl_ir.active_roster_count(team) >= 23:
                        break
                    _done_ir, _ = _irs.activate_player(
                        team, _q, getattr(self, 'current_date', None))
                    if _done_ir and hasattr(self, 'news_log'):
                        self.news_log.append({
                            'date': self.current_date,
                            'story': (
                                f"📋 {getattr(_q, 'first_name', '')} "
                                f"{getattr(_q, 'last_name', '')} activated "
                                f"from IR (healthy).")})
                if _healed_ir:
                    _rl_ir.scrub_team_lineup(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            blocked = _irs.healed_ltir_blocked(team)
        except Exception:
            return None
        if not blocked:
            return None
        _p, _short = blocked[0]
        _name = (f"{getattr(_p, 'first_name', '')} "
                 f"{getattr(_p, 'last_name', '')}").strip() or "player"
        _others = f" (+{len(blocked) - 1} more)" if len(blocked) > 1 else ""
        _room = (f"${_short:,} in cap room" if _short > 0
                 else "cap room (the shortfall could not be computed)")
        detail = (
            f"{_name}{_others} is healthy but still on LTIR -- a healthy "
            f"player cannot remain on LTIR under the CBA. The club needs "
            f"{_room} to bring {_name} back (his relief "
            f"comes off the pool on activation). Shed salary via trade, "
            f"waivers, or demotion -- or use auto-shed -- before advancing.")
        return {
            'id': 'ltir_compliance',
            'title': 'Healed player parked on LTIR',
            'detail': detail,
            'action_id': 'trade',
            'action_label': 'Open Trade Center',
            'auto_action': ('Auto-shed to activate',
                            lambda: self._auto_fix_ltir_activation(
                                team, _p)),
        }

    def _auto_fix_ltir_activation(self, team, player):
        """R6 scripted compliance: shed waiver-safe salary until healed
        LTIR players activate off LTIR.

        Batch (Copilot PR #13 F3): clears ALL currently-blocked healed
        players in one call, not just the named one -- a single headless
        round resolves a multi-player backlog (the headless auto-resolver
        allows 3 rounds; 4+ blocked players would otherwise strand the
        4th). Returns True when progress was made (at least one player
        activated -- other parked players get fresh blockers on the next
        round), False when no safe move exists for any of them. The
        headless blocker loop uses False to stop re-running a hopeless
        fix instead of burning rounds on it. Never raises.
        """
        try:
            import ir_system as _irs
            current_date = getattr(self, 'current_date', None)
            progressed = False
            msgs = []
            for _p, _short in _irs.healed_ltir_blocked(team):
                # Re-check: an earlier activation in this batch may have
                # already freed (or re-blocked) this player.
                if _irs.ir_status_of(_p) != "LTIR":
                    continue
                if bool(getattr(_p, "is_injured", False)):
                    continue
                ok, msg = _irs.auto_activate_healed_ltir(
                    team, _p, current_date)
                msgs.append(msg)
                if ok and _irs.ir_status_of(_p) == "None":
                    progressed = True
            try:
                self.add_news(
                    f"LTIR auto-compliance: {'; '.join(msgs) or 'nothing to do'}")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return progressed
        except Exception as e:
            try:
                self.add_news(f"LTIR auto-compliance failed: {e}")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return False

    def _report_ltir_stuck(self, team, stuck):
        """R6: surface stuck healed-LTIR players (no safe move) as news.

        A healed player may never sit on LTIR silently. Dedup key is
        (player, team, reason): a traded player re-reports at his new
        club, a changed shortfall re-reports, and a failed delivery is
        NOT marked reported (it retries tomorrow). Never raises.
        """
        if not stuck:
            return
        try:
            reported = getattr(self, "_ltir_stuck_reported", None)
            if reported is None:
                reported = self._ltir_stuck_reported = set()
            team_key = getattr(team, "id", None)
            if team_key is None:
                team_key = id(team)
            team_name = getattr(team, "team_name", None) or "a club"
            for _p, _name, _why in stuck:
                try:
                    p_key = getattr(_p, "id", None)
                    if p_key is None:
                        p_key = id(_p)
                    sig = (p_key, team_key, _why)
                    if sig in reported:
                        continue
                    self.add_news(
                        f"📋 {_name} ({team_name}) remains on LTIR -- {_why}")
                    reported.add(sig)
                except Exception:
                    continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _career_after_user_game(self, winner, loser, scores, home_team, away_team,
                                    went_ot: bool, sim_engine=None):
            """Board/profile/morale updates + post-match presser after user games."""
            try:
                team = self.user_team
                user_won = (winner == team)
                my_strength = self._career_team_strength(team)
                opp = away_team if home_team == team else home_team
                opp_strength = self._career_team_strength(opp)
                was_favorite = my_strength >= opp_strength

                delta = self.career.board.record_result(
                    user_won, went_ot, was_favorite,
                    today_iso=self.current_date.isoformat())
                self.career.profile.record_result(user_won, went_ot, is_playoff=False)

                # Board crisis (8-game skid, disastrous start): surface it as news.
                if self.career.board.last_crisis:
                    self.add_news("🏛️ " + self.career.board.last_crisis)

                # Dressing room mood swing
                for p in (getattr(team, "roster", []) or []):
                    m = getattr(p, "morale", 70) or 70
                    h = getattr(p, "happiness", 70) or 70
                    if user_won:
                        p.morale = min(100, m + 5)
                        p.happiness = min(100, h + 3)
                    else:
                        p.morale = max(1, m - 5)
                        p.happiness = max(0, h - 3)

                if self.career.board.sacked:
                    self._career_handle_sack()
                    return

                # Post-match presser -> interactive inbox message (no modal).
                # The press waits in the inbox; answers apply morale/board
                # effects exactly as the old popup did.
                if self._career_prompts_allowed():
                    from game_classes import EmailMessage
                    hs, aws = scores
                    score_str = f"{hs}-{aws}"
                    star = self._career_star_of_game(sim_engine, team)
                    ctx = {"n": "a few",
                           "drama": getattr(team, "_recent_drama", None)}
                    # League-memory callback (lane4): the press asks
                    # about the history with this opponent (revenge/
                    # fleecing/blowout/dirty hit), not just tonight.
                    # Also record tonight's controversial hit into
                    # memory so the NEXT meeting has a callback --
                    # record_dirty_hit had zero production callers.
                    try:
                        import revolutionary_systems as _rev_pg
                        _lg = getattr(self, "league", None)
                        _sy = getattr(_lg, "season_year", None)
                        for _d in (ctx.get("drama") or []):
                            if (isinstance(_d, dict)
                                    and _d.get("kind")
                                    == "controversial_hit"
                                    and _d.get("hitter_team")
                                    and _d.get("victim_team")):
                                _rev_pg.record_dirty_hit_memory(
                                    _lg,
                                    _d.get("hitter_team"),
                                    _d.get("victim_team"),
                                    season=_sy,
                                    date=self.current_date,
                                    player=_d.get("hitter"),
                                    victim_player=_d.get("victim"),
                                    suspension_games=int(
                                        _d.get("suspended", 0) or 0),
                                    injury=bool(_d.get("injury")))
                        _cb = _rev_pg.memory_callback_lines(
                            _lg, team, opp, season=_sy,
                            audience="media", limit=1)
                        if _cb:
                            ctx["memory_callback"] = _cb[0]
                    except Exception as _mem_e:
                        print(f"League-memory presser callback failed "
                              f"(non-fatal): {_mem_e}")
                    questions = manager_career.build_postmatch_presser(
                        team, opp, user_won, went_ot, score_str, star, ctx)
                    if questions:
                        opp_name = getattr(opp, 'team_name', 'the opposition')
                        self.send_email_to_user(EmailMessage(
                            sender="Media Relations", sender_type="Media",
                            subject=f"Post-match presser: {score_str} vs {opp_name}",
                            content=(f"Final: {score_str}. The press wants a word. "
                                     "Answer below -- your words move the dressing "
                                     "room and the board."),
                            date_sent=self.current_date, category="Media",
                            requires_response=True, priority=3,
                            action_type="postmatch_presser",
                            action_data={
                                "game_date": self.current_date.isoformat(),
                                "questions": questions,
                                "answered": [False] * len(questions),
                                "kind": "post-match",
                            }))
            except Exception as e:
                print(f"Career post-game error (non-fatal): {e}")

    def _career_prompts_allowed(self) -> bool:
            """Interactive prompts only for manual day-by-day play."""
            return (not getattr(self, "_bulk_simming", False)
                    and self.career.prompts_enabled
                    and not self.career.board.sacked)

    def _career_team_talk(self, opponent):
            """Show pre-match team talk. Returns sim boost multiplier, or None
            when the world was reloaded under a waiting talk (the caller must
            abort the stale day sim -- see _abort_day_sim).

            Screen + callback/session flow (gating: park-on-navigation): the
            talk is a full-screen focus card (not a popup); the answer arrives
            via on_done into a date-keyed Tier-B session that carries the full
            game context (opponent, situation) so a parked talk re-presents
            exactly. Navigating away PARKS the session -- the waiter is NOT
            released, the day sim stays paused on the talk, and a navbar
            resume chip brings the exact session back. Dismiss = defer
            ("not now"): an unanswered talk can never resolve as a silent
            neutral. "Say nothing" remains the explicit, deliberate neutral.
            """
            if not self._career_prompts_allowed():
                return 1.0
            get_pending_session = importlib.import_module("popup_system").get_pending_session
            my_strength = self._career_team_strength(self.user_team)
            opp_strength = self._career_team_strength(opponent)
            situation = "favorite" if my_strength > opp_strength + 5 else (
                "underdog" if opp_strength > my_strength + 5 else "even")
            if self.career.board.season_losses >= 3 and self._career_team_games() >= 4:
                # recent form check for "after_loss"
                pass
            context = {"situation": situation,
                       "opponent_name": getattr(opponent, "team_name", "the opposition")}
            try:
                _opp_id = getattr(opponent, "id", None)
                _opp_key = _opp_id or getattr(opponent, "team_name", "?")
                _date = self.current_date.isoformat()
            except Exception:
                _opp_id, _opp_key, _date = None, "?", "?"
            session_id = f"team_talk:{_date}:{_opp_key}"

            # Tier-B session carries the full context from creation so a
            # parked talk (navigation, save/load) re-presents exactly.
            # Plain data only -- this session is save-serialized.
            sess = get_pending_session(self, session_id)
            if sess is not None:
                try:
                    sess["kind"] = "team_talk"
                    tt = sess.get("team_talk")
                    if not isinstance(tt, dict):
                        tt = {}
                        sess["team_talk"] = tt
                    tt.update({
                        "when": "prematch",
                        "date": _date,
                        "opponent_id": _opp_id,
                        "opponent_name": context["opponent_name"],
                        "situation": situation,
                        "context": dict(context),
                        "parked": bool(tt.get("parked", False)),
                    })
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            # Stale sessions (other dates) can never be resumed -- their game
            # is gone. Prune so the dict stays small and honest.
            self._prune_team_talk_sessions(keep_date=_date)

            def _session_boost():
                try:
                    sess = get_pending_session(self, session_id)
                    prev = ((sess or {}).get("dialogs") or {}).get("talk") or {}
                    if prev.get("answered"):
                        return float(prev.get("boost", 1.0))
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return None

            prev_boost = _session_boost()
            if prev_boost is not None:
                # Consume-once: a parked answer is single-use; the next talk
                # (new date/opponent) starts clean.
                self._consume_team_talk_session(session_id)
                return prev_boost

            # Epoch guard: a save/load under a waiting talk orphans this
            # frame's game objects. on_game_loaded bumps the epoch and wakes
            # us; a mismatch here aborts instead of simming on dead state.
            # UI-agnostic: Tk dialog only when a Tk runtime is present.
            # Headless/Qt: fall through to neutral 1.0 via _ui_notify.
            try:
                _tk = importlib.import_module("tkinter")
            except ImportError:
                _tk = None
            if _tk is None:
                self._ui_notify("team_talk", opponent)
                return 1.0
            _epoch = getattr(self, "_team_talk_epoch", 0)
            wake = _tk.BooleanVar(master=self, value=False)
            self._active_team_talk = {
                "session_id": session_id, "wake": wake, "epoch": _epoch,
            }
            try:
                _view = self._present_team_talk_screen(sess, wake, _epoch)
                if _view is None:
                    # Screen could not present (genuine failure, not
                    # navigation): pre-existing fail-safe, not a silent park.
                    return 1.0
                self.wait_variable(wake)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            finally:
                try:
                    if getattr(self, "_active_team_talk", None) is not None and \
                            self._active_team_talk.get("wake") is wake:
                        self._active_team_talk = None
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if getattr(self, "_team_talk_epoch", 0) != _epoch:
                return None
            prev_boost = _session_boost()
            if prev_boost is not None:
                self._consume_team_talk_session(session_id)
                return prev_boost
            # Unreachable in practice: the waiter is released only by an
            # answer (navigation parks, never releases). Fail closed to the
            # pre-existing neutral only if something truly unexpected broke
            # the wait -- never silently mid-flow.
            return 1.0

    def _check_for_event_day(self):
            """Detect tentpole event days (draft, deadline, free agency).

            - Runs the entry draft once per year on June 23-25. (The draft used
              to be Monday-gated, so in seasons where June 23-25 had no Monday
              it was silently skipped entirely.)
            - Prompts the event-day hub once per year per event.
            State lives on the league object so it survives save/load.
            """
            try:
                get_todays_event = importlib.import_module("event_day_hubs").get_todays_event
                is_draft_day = importlib.import_module("event_day_hubs").is_draft_day
                prompt_event_day = importlib.import_module("event_day_hubs").prompt_event_day
            except Exception as e:
                # AttributeError too: CTk-absent bundles crashed here
                # (tkinter has no CTkFrame) killing simulate_day on
                # event days -- soak seeds 101/202/303/505, 2026-12-24.
                debug_print(f"Event-day hubs unavailable: {e}")
                return

            league = getattr(self.game_manager, 'league', None) or getattr(self, 'league', None)
            if league is None:
                return

            today = self.current_date
            year = today.year

            # Entry draft: run once per year inside the draft window. Runs BEFORE
            # the hub prompt so Draft Day Central shows the real draft class.
            if is_draft_day(today):
                held = set(getattr(league, 'draft_held_years', None) or [])
                if year not in held:
                    # Rights lifecycle BEFORE the draft: unsigned CHL prospects
                    # whose rights expire this summer re-enter THIS draft (the
                    # class generator folds league.draft_reentries in). The
                    # end_of_season backstop skips via the per-draft-year guard.
                    try:
                        league._rollover_draft_rights(reference_year=year)
                    except Exception:
                        debug_print("Draft-day rights rollover failed (non-fatal):")
                        import traceback
                        traceback.print_exc()
                    try:
                        self._hold_entry_draft(year)
                    except Exception:
                        debug_print(f"Entry draft failed for {year}:")
                        import traceback
                        traceback.print_exc()
                    else:
                        held.add(year)
                        league.draft_held_years = sorted(held)

            # Draft lottery: televised reveal on May 8, once per year. Runs the
            # real-odds lottery, delivers the inbox card (with a watch-the-reveal
            # action), and applies fan/room reactions for the user's team.
            try:
                from draft_lottery import LOTTERY_DAY_MONTH, LOTTERY_DAY_DAY
                if (today.month, today.day) == (LOTTERY_DAY_MONTH, LOTTERY_DAY_DAY):
                    lotto_held = set(getattr(league, 'lottery_held_years', None) or [])
                    if year not in lotto_held:
                        try:
                            self._hold_draft_lottery(year)
                        except Exception:
                            debug_print("Draft lottery failed (non-fatal):")
                            import traceback
                            traceback.print_exc()
                        else:
                            lotto_held.add(year)
                            league.lottery_held_years = sorted(lotto_held)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # International windows: Olympics (rosters announced Feb 9, medals
            # Feb 22 of Olympic years -- the NHL goes dark Feb 10-24 via the
            # olympic_break in schedule generation) and World Championship
            # (May 12), each once per year. Instant lightweight resolution +
            # inbox card. Catch-up semantics live in the helper so a skipped
            # date still fires late, idempotently.
            try:
                self._daily_international_window(today, year, league)
            except Exception:
                debug_print("International window failed (non-fatal):")
                import traceback
                traceback.print_exc()

    def _close_trade_deadline(self, mgr):
            """3 PM: lock trading, announce the freeze, kill the clock."""
            try:
                mgr.deadline_passed = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                from game_classes import EmailGenerator
                email = EmailGenerator.create_league_announcement_email(
                    "Trade Deadline Has Passed",
                    "The 3:00 PM ET trade deadline has passed. No further trades "
                    "may be completed this season.\n\n"
                    f"League deals today: "
                    f"{mgr.deadline_stats.get('total_trades', 0)}.")
                email.is_urgent = True
                email.priority = 4
                self.send_email_to_user(email)
            except Exception as _ee:
                print(f"WARNING: deadline email failed: {_ee}")
            print("⏰ Trade deadline passed (3:00 PM ET). Trading locked.")
            # Wave B D48: deadline respect decay -- the deadline frenzy's warmth
            # and grudges fade toward each GM's stature-derived baseline
            # (asymmetric: goodwill k=0.25, forgiveness k=0.10).
            try:
                import reputation_system as _rs
                _rs.decay_gm_respect(getattr(self, "league", None))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _credit_nhl_games_played(self, home_team, away_team, preseason=False):
            """Career NHL GP counter: one credit per rostered player per
            completed NHL game. This is the service-time half of waiver
            exemption (age is the other half) -- previously a frozen dice
            roll, now a number that actually moves with the season.
            Preseason exhibitions never count (like the real league)."""
            if preseason:
                return
            for _t in (home_team, away_team):
                try:
                    for _p in list(getattr(_t, "roster", None) or []):
                        try:
                            _p.nhl_games_played = int(
                                getattr(_p, "nhl_games_played", 0) or 0) + 1
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

    def _deadline_tick_activity(self, mgr, tick):
            """Real AI-vs-AI trades for one 30-minute deadline window, scaled
            by urgency as 3 PM approaches. Deals execute for real (rosters
            change) and break as news."""
            import random
            import trade_engine as te
            import trade_storylines as tsl
            league = getattr(getattr(self, 'game_manager', None), 'league', None) \
                or getattr(self, 'league', None)
            if league is None:
                return
            user_name = getattr(getattr(self, 'user_team', None), 'team_name', '')
            teams = [t for t in getattr(league, 'teams', [])
                     if getattr(t, 'team_name', '') != user_name
                     and getattr(t, 'league_name', 'National Hockey League')
                     == 'National Hockey League']
            if not teams:
                return
            prog = mgr.clock_progress()
            # 0-3 real deals per window, more as the deadline nears.
            random.shuffle(teams)
            deals = 0
            for team in teams:
                if deals >= 3:
                    break
                if random.random() > tsl.ai_initiative_odds(self, team) * 0.45:
                    continue
                if self._try_ai_ai_deadline_deal(team, teams, te, tsl, mgr):
                    deals += 1
            # Trade-market bidding rounds advance once per deadline tick
            # (additive; the organic tick cap above is untouched).
            try:
                import trade_market
                trade_market.process_deadline_tick(
                    self, getattr(getattr(self, 'game_manager', None), 'league', None)
                    or getattr(self, 'league', None), mgr)
            except Exception as e:
                print(f"Trade market tick error (non-fatal): {e}")

    def _deliver_outdoor_pregame(self, info, home_team, away_team):
            """Inbox billing card for a Winter Classic / Stadium Series game.

            Fires once per outdoor game (~3/season), so it never spams. Wrapped
            defensively at every call site.
            """
            try:
                import outdoor_games as _ogd
                from headlines import deliver_spec as _deliver_spec
                pres = _ogd.pregame_presentation(info)
                _deliver_spec(self, {
                    "kind": "outdoor_pregame",
                    "event": info.get("event", "Outdoor Game"),
                    "home": home_team.team_name,
                    "away": away_team.team_name,
                    "venue_line": pres["venue_line"],
                    "alumni_line": pres["alumni_line"],
                    "rivalry_line": pres["rivalry_line"],
                    "involved": (home_team.team_name, away_team.team_name),
                })
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _dispatch_scout_value_tips(self):
            """Monthly pro-scout value reads -- for the USER and every AI GM.

            Even playing field: every team's Head Scout / Professional Scouts
            file their reads on the 1st. The user gets reads in the news feed;
            AI teams store theirs on the team object where their trade logic
            reads them (see trade_engine.scout_adjusted_value).

            Whether a read is RIGHT depends directly on that scout's
            judging_player_ability -- elite scouts spot real value, bad scouts
            chase ghosts. Same rules for silicon and flesh.

            Wave 1 (information asymmetry):
            - Every read is filed in the team's tip ledger via
              record_tip_call() and graded later against what actually
              happened -- the scout's track record, not hidden JPA, is what
              the user sees.
            - Design law: reads show evidence, uncertainty, provenance and
              the person responsible. Never "buy low" / "sell high".
            """
            try:
                import analytics_scouting as scout_mod
                import random as _r
            except ImportError:
                return
            try:
                league = self.league
                teams = list(getattr(league, "teams", []) or [])
                if not teams:
                    return
                try:
                    from game_classes import StaffRole
                    pro_roles = {StaffRole.HEAD_SCOUT, StaffRole.PROFESSIONAL_SCOUT}
                except Exception:
                    pro_roles = set()
                all_players = []
                for t in teams:
                    all_players.extend(getattr(t, "roster", []) or [])
                if not all_players:
                    return
                # Prospects get the same analytics treatment: every club's
                # farm pool is scanned for standouts, so underlying farm
                # numbers (not just pedigree) move prospect trade value.
                all_prospects = []
                for t in teams:
                    all_prospects.extend(getattr(t, "prospects", []) or [])
                # Signed minor-leaguers: same light farm metrics as the
                # prospects, labeled AHL so the scout card reads honestly.
                # This is the gem-finder for the farm -- cheap NHLe /
                # expectation / plus-minus reads, not NHL-grade shot
                # tracking, so the monthly pass stays fast.
                all_ahl = []
                for t in teams:
                    all_ahl.extend(getattr(t, "ahl_roster", []) or [])
                date_str = str(getattr(self, "current_date",
                                       __import__("datetime").date.today()))
                for team in teams:
                    scout_mod.ensure_analytics_fields(team)
                    staff = list(getattr(team, "staff", []) or [])
                    scouts = [s for s in staff
                              if getattr(s, "role", None) in pro_roles] if pro_roles else []
                    if not scouts:
                        continue
                    # Fresh sheet each month; stale reads don't linger.
                    team.scout_buy_tips = {}
                    team.scout_sell_tips = {}
                    for s in scouts:
                        scout_mod.ensure_analytics_fields(s)
                        # Tip cadence scales with the scout's eye (1-20 scale).
                        jpa20 = scout_mod._scout_jpa(s)
                        tip_chance = 0.20 + 0.50 * (jpa20 - 1) / 19.0
                        if _r.random() > tip_chance:
                            continue
                        buy_tips = scout_mod.scout_value_tips(
                            s, all_players, teams,
                            user_team=team, limit=2)
                        sell_tips = scout_mod.scout_sell_high_tips(
                            s, team, limit=2)
                        # Prospect reads ride the same rails: filed into the
                        # buy-tip book, graded by the same ledger, priced by
                        # scout_adjusted_value(), and printed to the user's
                        # news feed below. Analytics matter for the kids too.
                        prospect_tips = []
                        if all_prospects:
                            try:
                                prospect_tips = scout_mod.scout_prospect_tips(
                                    s, all_prospects, user_team=team, limit=2)
                            except Exception:
                                prospect_tips = []
                        ahl_tips = []
                        if all_ahl:
                            try:
                                ahl_tips = scout_mod.scout_prospect_tips(
                                    s, all_ahl, user_team=team, limit=2,
                                    kind="AHL")
                            except Exception:
                                ahl_tips = []
                        buy_tips = (list(buy_tips) + list(prospect_tips)
                                    + list(ahl_tips))
                        # File every read in the ledger: the scout's call is
                        # graded against what happens later. This is what
                        # builds (or exposes) track records.
                        for tip in buy_tips:
                            try:
                                scout_mod.record_tip_call(
                                    s, team, "buy", tip["player"], date_str,
                                    reason=tip.get("reason", ""))
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        for tip in sell_tips:
                            try:
                                scout_mod.record_tip_call(
                                    s, team, "sell", tip["player"], date_str,
                                    reason=tip.get("reason", ""))
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        # Tips are private to the club whose scout filed them --
                        # filed where the trade engine reads them, and shown on
                        # the scout's own staff card (open reads). They are
                        # NEVER broadcast in the news feed: no league-wide
                        # "hey look what someone found". The news feed carries
                        # performance headlines (hat tricks, shutouts); scout
                        # reads are your staff's private reports to you.
                        bt = getattr(team, "scout_buy_tips", None)
                        if bt is None:
                            team.scout_buy_tips = bt = {}
                        st = getattr(team, "scout_sell_tips", None)
                        if st is None:
                            team.scout_sell_tips = st = {}
                        for tip in buy_tips:
                            p = tip["player"]
                            pid = getattr(p, "id", id(p))
                            bt[pid] = {"jpa": tip["scout_jpa"],
                                       "correct": tip["correct"],
                                       "scout": tip["scout"],
                                       "scout_id": getattr(s, "id", ""),
                                       "name": tip.get("name", "?"),
                                       "pteam": tip.get("team", "?"),
                                       "kind": tip.get("kind", ""),
                                       "reason": tip.get("reason", ""),
                                       "risks": list(tip.get("risks", "") or []),
                                       "confidence": tip.get("confidence", "")}
                        for tip in sell_tips:
                            p = tip["player"]
                            pid = getattr(p, "id", id(p))
                            st[pid] = {"jpa": tip["scout_jpa"],
                                       "correct": tip["correct"],
                                       "scout": tip["scout"],
                                       "scout_id": getattr(s, "id", ""),
                                       "name": tip.get("name", "?"),
                                       "kind": tip.get("kind", ""),
                                       "reason": tip.get("reason", ""),
                                       "risks": list(tip.get("risks", "") or []),
                                       "confidence": tip.get("confidence", "")}
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _find_inbox_player(self, data):
            """Locate a player referenced by an inbox action (id, then name)."""
            pid = (data or {}).get("player_id")
            name = (data or {}).get("player_name")
            league = getattr(self, "league", None)
            pools = []
            try:
                for t in (getattr(league, "teams", []) or []):
                    pools.append(list(getattr(t, "roster", []) or []))
                pools.append(list(getattr(league, "free_agents", []) or []))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            for pool in pools:
                for p in pool:
                    if pid and getattr(p, "id", None) == pid:
                        return p
            if name:
                for pool in pools:
                    for p in pool:
                        if getattr(p, "full_name", "") == name:
                            return p
            return None

    def _floor_compliance_blocker(self):
            """Return a blocker dict if the NHL roster sits under the salary
            floor (D46, Wave B).

            The floor is a hard league rule (real NHL): the day can't advance
            while the club is under it. The action sends the user to free
            agency -- signing is the fix. AI clubs never reach this state:
            ai_consider_trade rejects self-inflicted floor breaches and
            _enforce_salary_floor signs them back up the same day.
            """
            team = getattr(self, 'user_team', None)
            if team is None:
                return None
            # PD-21 market-first: Jul 1-14 the human floor window is
            # real (no day-blocker); Jul 15 hard floor applies.
            try:
                import exploit_rulings_pd21 as _pd21_hfloor
                if _pd21_hfloor.floor_market_window(
                        getattr(self, 'current_date', None)):
                    return None
            except Exception:
                pass
            try:
                from salary_cap_system import cap_breakdown
                bd = cap_breakdown(team)
            except Exception:
                return None
            if not bd.get("under_floor"):
                return None
            short = int(bd.get("floor", 0)) - int(bd.get("total", 0))
            _blocker = {
                'id': 'salary_floor',
                'title': 'Roster under the salary floor',
                'detail': (f"Payroll ${bd['total']/1e6:.2f}M is ${short/1e6:.2f}M "
                           f"under the ${bd['floor']/1e6:.2f}M salary floor. "
                           f"Sign free agents to reach the floor before advancing."),
                # UI-agnostic action: native UI resolves 'action_id' to the
                # free-agents screen. The old ('Open Free Agency',
                # self.open_free_agency_window) tuple raised AttributeError
                # at construction (Tkinter-only method never ported) and was
                # silently swallowed -- the floor blocker never appeared.
                'action_id': 'free_agency',
                'action_label': 'Open Free Agency',
            }
            # SIM1 (2026-10-07): headless sims have no user to sign FAs --
            # without an auto_action a sub-floor user club freezes the
            # calendar permanently. Reuse the AI floor-enforcement logic
            # (same signings the AI clubs get via ai_roster_compliance).
            # Delegate lane: a real user gets the same option as
            # "Delegate to Assistant GM" -- it only runs on their click,
            # with a report and undo (assistant_gm_delegate).
            _app = self
            def _auto_floor(_t=team, _a=_app):
                try:
                    _aim = _a.ai_manager
                    try:
                        _aim._league_ref = getattr(_a, 'league', None)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    _n = _aim._enforce_salary_floor(
                        _t, _a.free_agents,
                        getattr(_a, 'current_date', None))
                    _a.add_news(f"Auto-signed {_n} free agent(s) to "
                                f"reach the salary floor.")
                except Exception as e:
                    _a.add_news(f"Auto floor-compliance failed: {e}")
            _blocker['auto_action'] = ('Auto-sign to floor', _auto_floor)
            return _blocker

    def _generate_weekly_email_summary(self):
            """Generate a weekly email summary instead of daily emails to reduce CPU load"""
            try:
                # Only generate if there have been significant events this week
                recent_news = [item for item in self.news_log 
                              if item.get('date') and 
                              (self.current_date - item['date']).days <= 7]

                if len(recent_news) >= 3:  # Only send if there's enough news
                    self._generate_daily_emails()
            except Exception as e:
                print(f"Error generating weekly email summary: {e}")

    def _get_user_game_mode(self):
            """How the user's own games are presented. Migrates legacy bool."""
            try:
                sim = self.get_settings().get('simulation', {})
                mode = sim.get('user_game_mode')
                if mode in ('quick', 'watch', 'ask'):
                    return mode
                if sim.get('use_game_viewer', False):
                    return 'watch'
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return 'ask'

    def _grudge_week_market(self, game_date, home_team, away_team):
            """Market a genuine feud as grudge week (sellout talk, loud billing).

            Returns True when marketed; the matchup+date is tracked so the
            post-game check can call out hollow overhype honestly.
            """
            try:
                from narrative_ledger import get_ledger as _gl
                _led = _gl(self)
                _mw = float(_led.memory_weight(home_team.team_name,
                                               away_team.team_name) or 0.0)
                if _mw < 60.0:
                    return False
                _mk = (home_team.team_name, away_team.team_name, str(game_date))
                _gm = getattr(self, "_grudge_marketed", None)
                if not isinstance(_gm, set):
                    _gm = set()
                    self._grudge_marketed = _gm
                _gm.add(_mk)
                self.add_news(
                    f"Grudge week in "
                    f"{getattr(home_team, 'city', home_team.team_name)}: "
                    f"{away_team.team_name} @ {home_team.team_name} -- "
                    f"the building is sold out and shaking. This one matters.")
                return True
            except Exception:
                return False

    def _inbox_contract_result(self, kind, person, name, salary, years,
                                   asking_price, extension, clause_kind="none",
                                   clause_list_size=10, reject_note=None):
            """FM24/EHM-style: contract news lands in the inbox. Counter-offers
            arrive as interactive messages (accept / new offer / walk away).

            clause_kind/size travel with a counter so the trade protection the
            user offered is still on the table when the inbox accept lands.
            reject_note overrides the rejected text (e.g. league-office veto)."""
            from game_classes import EmailMessage
            import trade_engine as _te3
            pid = getattr(person, "id", None)
            base = dict(sender="Agent", sender_type="Agent",
                        date_sent=date.today(), category="Contracts",
                        related_player_id=pid, priority=3, is_important=True)
            _clause_txt = _te3.clause_offer_label(clause_kind, clause_list_size) \
                if (clause_kind or "none") != "none" else ""
            if kind == "accepted":
                term = "extension" if extension else "contract"
                _prot = (f" It carries {_clause_txt}."
                         if _clause_txt else "")
                msg = EmailMessage(
                    subject=f"Signed: {name}",
                    content=(f"{name} has agreed to terms: "
                             f"${salary:,} per year over {years} year(s).{_prot}\n\n"
                             f"The {term} is finalized and the paperwork is filed "
                             f"with the league office."),
                    **base)
            elif kind == "rejected":
                _rej_text = (reject_note or
                             (f"{name} has rejected your offer of "
                              f"${salary:,} per year outright and is not "
                              f"countering at this time.\n\n"
                              f"His camp feels the number needs to be "
                              f"significantly higher before talks resume."))
                msg = EmailMessage(
                    subject=f"Talks break down: {name}",
                    content=_rej_text,
                    **base)
            else:  # counter -- interactive
                _still = (f" Your {_clause_txt} offer is still on the table."
                          if _clause_txt else "")
                # Market-demand signal: WHY the ask is what it is (qualitative).
                _msig = ""
                _ss3, _spos3 = "balanced", None
                try:
                    _gns3 = importlib.import_module("popup_system").get_negotiation_session
                    from salary_cap_system import \
                        scarcity_signal_text as _sst3
                    _ns3 = _gns3(self, person, defaults={})
                    _ss3 = str((_ns3 or {}).get("scarcity_signal", "balanced"))
                    _spos3 = (_ns3 or {}).get("scarcity_pos")
                    if _ss3 and _ss3 != "balanced":
                        _msig = "\n\nMarket: " + _sst3(_ss3, _spos3)
                except Exception:
                    _msig = ""
                msg = EmailMessage(
                    subject=f"Counter-offer: {name}",
                    content=(f"{name}'s camp has rejected your offer of "
                             f"${salary:,} per year, but they are willing to "
                             f"sign for ${asking_price:,} per year over "
                             f"{years} year(s).{_still}{_msig}\n\n"
                             f"Respond below -- the offer waits for you."),
                    requires_response=True,
                    action_type="contract_counter",
                    action_data={"player_id": pid, "player_name": name,
                                 "asking_price": int(asking_price),
                                 "years": int(years),
                                 "is_extension": bool(extension),
                                 "clause_kind": clause_kind or "none",
                                 "clause_list_size": int(clause_list_size or 10),
                                 "scarcity_signal": _ss3,
                                 "scarcity_pos": _spos3},
                    **base)
            self.send_email_to_user(msg)

    def _is_user_game_day(self) -> bool:
            """Cached check: does the user team play today?"""
            try:
                today = getattr(self, 'current_date', None)
                if getattr(self, '_user_game_day_cache_date', None) == today:
                    return bool(getattr(self, '_user_game_day_cache', False))
                val = self._career_user_game_today() is not None
                self._user_game_day_cache = val
                self._user_game_day_cache_date = today
                return val
            except Exception:
                return False

    def _narrative_postgame(self, sim_engine, home_team, away_team,
                                  scores, went_ot=False, shootout=False,
                                  roll_incidents=True, deliver_headlines=False,
                                  game_date=None):
            """Shared post-game narrative hook (narrative_incidents.py).

            Rolls incidents for engines that don't model them live (AdvGS),
            records game stories for both engines, logs career moments to the
            players who earned them, and feeds the fight count back onto the
            sim so the grudge-week grader sees real numbers.
            Headlines only when deliver_headlines (user-involved games).
            Never raises; never touches scoring or stats.
            """
            try:
                import narrative_incidents as _ni
                from narrative_ledger import active_ledger
                home_score, away_score = scores[0], scores[1]
                rivalries = getattr(getattr(self, "league", None),
                                    "rivalries", None) or []
                res = _ni.process_postgame(
                    sim_engine, home_team, away_team,
                    int(home_score), int(away_score),
                    went_ot=bool(went_ot), shootout=bool(shootout),
                    rivalries=rivalries, ledger=active_ledger(),
                    roll_incidents=bool(roll_incidents),
                    game_date=game_date,
                    season_year=getattr(getattr(self, "league", None),
                                        "season_year", None))
                if roll_incidents and sim_engine is not None:
                    try:
                        if not getattr(sim_engine, "_fights_total", 0):
                            sim_engine._fights_total = int(res.get("fights", 0))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Drama layer: turn tonight's incidents into consequences --
                # rivalry heat, headlines, DoPS fines, room morale, press
                # hooks. Single consumer per game (fed only by rolled
                # incidents; GameSim did its own live), so neither engine
                # can double-fire. Skipped for preseason exhibitions.
                try:
                    _ut = getattr(self, "user_team", None)
                    _ni.apply_incident_consequences(
                        self, home_team, away_team,
                        res.get("incidents"), res.get("incident_details"),
                        bool(res.get("brawl")), (home_score, away_score),
                        game_date, _ut, rivalries)
                    # Item 4 (additive): DoPS review for live borderline hits.
                    # Full-detail GameSim games record their hits on the sim
                    # engine (roll_incidents=False above), so the rolled path
                    # never fires on this branch -- each live hit gets the
                    # same suspension-or-fine decision exactly once. Quick-sim
                    # engines never stash hits, so this is a no-op there.
                    _ni.apply_live_dops_reviews(
                        self, sim_engine, home_team, away_team,
                        (home_score, away_score), game_date, _ut, rivalries)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if deliver_headlines and res.get("stories"):
                    try:
                        from headlines import deliver_spec as _deliver_spec
                        for _st in res["stories"]:
                            _deliver_spec(self, {
                                "kind": "game_story",
                                "story_kind": _st.get("kind", ""),
                                "text": _st.get("text", ""),
                                "home": _st.get("home", ""),
                                "away": _st.get("away", ""),
                                "involved": _st.get("involved", ()),
                                # Clutch tag epithet (additive): headlines.py
                                # colors the story for a tagged subject.
                                "epithet": _st.get("epithet", ""),
                            })
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                elif res.get("stories"):
                    # Narrative ignition (Muck 2026-10-02): AI-game stories
                    # don't vanish anymore -- they accumulate for the end-of-day
                    # "Around the League" digest.
                    try:
                        import league_digest as _ld
                        _ld.collect_game_stories(self, res["stories"])
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                return res
            except Exception:
                return {}

    def _process_career_daily(self):
            """FM-style daily career processing: board, happiness, youth, press."""
            try:
                career = self.career
                team = self.user_team
                if team is None:
                    return
                # 1. First-run: set board expectation from squad strength
                if not getattr(career, "career_start_date", None):
                    career.career_start_date = self.current_date.isoformat()
                    strength = self._career_team_strength(team)
                    try:
                        career.board.auto_expectation(strength)
                    except AttributeError:
                        _log.debug("suppressed exception", exc_info=True)  # SimpleNamespace board in headless mode
                    ages = [getattr(p, "age", 27) or 27
                            for p in (getattr(team, "roster", []) or [])]
                    avg_age = sum(ages) / len(ages) if ages else 27.0
                    career.board.on_hired(strength, avg_age,
                                          self.current_date.isoformat())
                    exp = manager_career.EXPECTATIONS[career.board.expectation]
                    from game_classes import EmailMessage
                    self.send_email_to_user(EmailMessage(
                        sender="Board of Directors", sender_type="Owner",
                        subject="Season expectations",
                        content=(f"Welcome to {team.team_name}.\n\n"
                                 f"The board's expectation this season is: {exp['label']}.\n"
                                 f"{exp['description']}\n\n"
                                 f"Your owner: {career.board.owner.label}.\n"
                                 f"Board confidence starts at {career.board.confidence}/100. "
                                 f"The board reviews progress monthly — it judges trends, "
                                 f"not single games. If things go badly, you can request "
                                 f"a meeting with the owner from the Manager Hub to ask "
                                 f"for patience. In your first season the board won't "
                                 f"pull the plug over a bumpy year -- barring a genuine "
                                 f"disaster, confidence floors at 1 and you'll get an "
                                 f"owner meeting instead. From year two on, if "
                                 f"confidence hits zero, you're gone."),
                        date_sent=self.current_date, category="General",
                        is_important=True))
                # 2. Weekly update: happiness, concerns, training effects
                if self.current_date.weekday() == 0:
                    self._career_weekly_update()
                # 3. Monthly board review (first Monday of month)
                if self.current_date.weekday() == 0 and self.current_date.day <= 7:
                    self._career_board_review()
                # 5. Matchday: scout report + pre-match presser
                self._career_matchday_pre()
            except Exception as e:
                print(f"Career daily error (non-fatal): {e}")

    def _process_player_development(self):
            """Process weekly player development for all teams"""
            if not hasattr(self, 'development_engine') or self.development_engine is None:
                return

            try:
                development_events = []
                # Per-tick cache: (player, drill) -> coaching multiplier, so
                # the breakdown is priced once per player per drill.
                _coach_cache = {}

                for team in self.league.teams:
                    for roster_type, roster_list in (('roster', team.roster),
                                                       ('ahl', team.ahl_roster),
                                                       ('prospects', team.prospects)):
                        for player in roster_list:
                            try:
                                # Skip if player has no potential info
                                if not hasattr(player, 'potential_info') or player.potential_info is None:
                                    continue

                                # Get player's development stage
                                stage = self.development_engine.get_development_stage(player)

                                # Calculate base development rate
                                base_rate = self.development_engine.calculate_base_development_rate(player)

                                # Apply training modifier based on roster type
                                training_modifier = 1.0
                                if roster_type == 'ahl':
                                    training_modifier = 1.15  # AHL provides more development time
                                elif roster_type == 'prospects':
                                    training_modifier = 1.25  # Prospects focus on development
                                elif roster_type == 'roster':
                                    training_modifier = 0.9  # NHL focuses on performance, less development

                                # Calculate weekly development (scaled from annual to weekly)
                                weekly_rate = (base_rate * training_modifier) / 52.0

                                # FM training schedule: user's weekly schedule modifies development
                                try:
                                    if team == self.user_team:
                                        weekly_rate *= self.career.training.weekly_effects()["development_mult"]
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)

                                # Apply development to attributes based on player age and stage.
                                # The age gates slide with the player's development arc
                                # (late bloomers develop longer, early peaks decline
                                # sooner) -- the gates themselves are untouched.
                                try:
                                    from game_classes import arc_peak_shift as _arc_shift
                                    _shift = _arc_shift(player)
                                except Exception:
                                    _shift = 0
                                if player.age <= 27 + _shift:  # Only develop younger players
                                    import random

                                    # Determine which attributes can develop
                                    developable_attrs = self._get_developable_attributes(player)
                                    # Coaching parity: this club's staff shapes the
                                    # weekly tick exactly the way they shape a
                                    # practice session (same model, all 32 teams).
                                    # D8: bench quality splits by roster -- AHL
                                    # skaters learn from the AHL bench, prospects
                                    # from their junior/college/Euro program.
                                    _asg8 = ("nhl" if roster_type == "roster"
                                             else ("ahl" if roster_type == "ahl"
                                                   else "overseas"))
                                    coach_mults = self._weekly_coaching_mults(
                                        team, player, developable_attrs,
                                        _coach_cache, assignment=_asg8)

                                    for attr in developable_attrs:
                                        if hasattr(player, attr):
                                            current_val = getattr(player, attr)
                                            # Potential and attributes are on the native 1-100 scale.
                                            # (potential_info fields are generated 60-100).
                                            try:
                                                ceiling_raw = player.potential_info.get_potential_for_attribute(attr)
                                            except Exception:
                                                ceiling_raw = 75
                                            max_val = ceiling_raw

                                            # Check if there's room to grow
                                            if current_val < max_val and current_val < 100:
                                                # Small chance of improvement each week
                                                improvement_chance = (weekly_rate * 0.15
                                                                      * coach_mults.get(attr, 1.0))

                                                if random.random() < improvement_chance:
                                                    new_val = min(current_val + 1, max_val, 100)
                                                    setattr(player, attr, new_val)

                                                    # Track significant improvements
                                                    if team == self.user_team and new_val >= 75:
                                                        development_events.append({
                                                            'player': player,
                                                            'attribute': attr,
                                                            'old_value': current_val,
                                                            'new_value': new_val
                                                        })

                                # Age-related decline for older players (arc slides the gate)
                                elif player.age >= 33 + _shift:
                                    import random
                                    decline_chance = (player.age - 32) * 0.02  # 2% per year over 32

                                    if random.random() < decline_chance:
                                        physical_attrs = ['skating', 'strength', 'speed']
                                        decline_attr = random.choice([a for a in physical_attrs if hasattr(player, a)])
                                        if decline_attr:
                                            current_val = getattr(player, decline_attr)
                                            if current_val > 5:  # Don't go below 5
                                                setattr(player, decline_attr, current_val - 1)

                            except Exception as e:
                                continue  # Skip player on error

                # Notify user of significant developments on their team
                if development_events:
                    for event in development_events[:3]:  # Limit to 3 notifications per week
                        player = event['player']
                        attr_display = event['attribute'].replace('_', ' ').title()
                        story = f"DEVELOPMENT: {player.full_name}'s {attr_display} has improved to {event['new_value']}!"
                        self.news_log.append({'date': self.current_date, 'story': story})

            except Exception as e:
                print(f"Error processing player development: {e}")

    def _process_room_politics_weekly(self):
            """Weekly room-politics tick (module 03, Wave 2): practice plans are
            executed, captaincy crises surface, demanding coaches' shelf life
            ticks. User and AI teams run the same engine; only the choices
            differ (the GM's vs automated)."""
            try:
                _dr = importlib.import_module("dressing_room")
                league = getattr(self, "league", None)
                teams = list(getattr(league, "teams", []) or [])
                date_str = ""
                try:
                    date_str = self.current_date.isoformat()
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                for team in teams:
                    try:
                        # Multiplayer parity: a club run by a remote human gets
                        # the user's tick (their stored plan runs; crises are
                        # flagged for the human's decision), never the AI tick.
                        _human = _dr.is_user_team(
                            team, getattr(self, "game_manager", self))
                        if not _human:
                            try:
                                import game_classes as _gc
                                _human = bool(_gc.is_human_managed(team))
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        if _human:
                            _urt = _dr.user_room_politics_tick(
                                team, date_str=date_str, league=league)
                            # Coach's leash, surfaced: the human GM decides --
                            # never an auto-firing. One alert per hot-seat
                            # episode; the flag clears (and re-arms) in
                            # coach_hot_seat_check when the seat cools.
                            try:
                                _hs = (_urt or {}).get("coach_hot_seat")
                                if isinstance(_hs, dict) and _hs.get("coach_name"):
                                    _drf = _dr.ensure_dressing_room_fields(team)
                                    if not _drf.get("coach_hot_seat_surfaced"):
                                        _drf["coach_hot_seat_surfaced"] = True
                                        self._alert_coach_hot_seat(
                                            team, _hs, date_str)
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        else:
                            _dr.ai_room_politics_tick(
                                team, date_str=date_str, league=league, app=self)
                    except Exception:
                        continue
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _alert_coach_hot_seat(self, team, hot, date_str):
        """Surface the coach hot-seat flag to the human GM (S3: this
        existed only on the legacy Tk GUI class; GameManager's weekly
        room-politics tick called it and the AttributeError was
        swallowed, so the alert never fired). One inbox alert per
        episode; the decision stays human."""
        try:
            from headlines import deliver as _deliver
            from game_classes import EmailMessage
            coach_name = hot.get("coach_name", "your head coach")
            pitch = hot.get("pitch") or ""
            body = (
                f"{coach_name}'s seat is getting warm. Trust is at "
                f"{hot.get('trust', '?')}/100 with the club pacing "
                f"{hot.get('pace', '?')} against a "
                f"{hot.get('expectation', 'board')} expectation "
                f"({hot.get('expected', '?')} pts pace).")
            if pitch:
                body += f"\n\nHis case for staying: {pitch}"
            body += ("\n\nThis is your call, not the board's -- open the "
                     "Dressing Room to back him, warn him, or make a change.")
            tname = getattr(team, "team_name", "")
            _deliver(self, EmailMessage(
                sender="Owner's office", sender_type="Staff",
                subject=f"Hot seat: {coach_name}",
                content=body, category="General",
                is_important=True, priority=3), involved=(tname,))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _process_single_game_result(self, game_date, home_team, away_team, winner, loser, scores, events, notable_events, sim_engine,
                                          stats_from_events=True, preseason=False):
            """Process a single game result - used for user team games.

            stats_from_events: when True (default), player season stats are
                derived from notable_events. Pass False when the sim engine
                (e.g. GameSim) already updated player.stats itself, to avoid
                double counting.
            preseason: exhibition -- the result is stored for viewing but
                never touches the standings.
            """
            # S2-1 engine check (defense in depth): a GameSim that
            # flushed season stats, or any preseason game, must never
            # also take the event-derived stat pass.
            if preseason or getattr(sim_engine, "_season_stats_flushed", False) \
                    or type(sim_engine).__name__ == "GameSim":
                stats_from_events = False
            # ATOMICITY (data-integrity): normalize + snapshot before ANY
            # mutation. Malformed notable events (non-dict entries) carry no
            # interpretable data -- drop them up front so every downstream
            # consumer can rely on the dict shape instead of each guarding
            # separately.
            (notable_events, _ABSENT, _MISSING, _standings_snap, _teamrec_snap,
             _statline_snap, _starattr_snap, _media_snap, _newslog_snap, _newsstories_snap,
             _gameresults_snap, _rbd_snap, _rbm_snap, _recent_snap, _grudge_snap) = self._snapshot_game_result_state(
                game_date, home_team, away_team, notable_events, preseason)

            try:
                # Update league standings (safely) -- never for preseason.
                self._apply_game_result_body(
                    game_date, home_team, away_team, winner, loser, scores,
                    events, notable_events, sim_engine, stats_from_events,
                    preseason)
                # Club finances (Item 4): book the home gate. Inside
                # the try but self-guarded + idempotent per matchup, so
                # a finances failure never rolls back a played game and
                # a re-processed game never double-books.
                try:
                    import club_finances as _cf_gate
                    _cf_gate.record_home_gate(
                        home_team, away_team, game_date,
                        preseason=bool(preseason))
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            except Exception as _psr_e:
                # Roll back every mutation the body above can make, in place
                # (object identity preserved for live references), then
                # re-raise: the caller sees the failure and the game can be
                # re-processed cleanly with no double-counts or twins.
                #
                # Restored: standings rows (a body-created phantom row is
                # deleted, not kept); Team record mirrors; player stat
                # sheets; the three-star player attributes (game_stars,
                # playoff_stars, game7_stars, career_moments); media_events;
                # news_log + the news_stories mirror; game_results plus the
                # date/matchup index entries plus team.recent_results; and
                # _grudge_marketed membership.
                #
                # Deliberately NOT covered: player.nhl_games_played is
                # credited by the caller BEFORE this function runs, so this
                # backstop cannot unwind it -- a re-raise + retry
                # double-credits service time (pre-existing; unwinding it
                # would require moving the credit into this function, i.e. a
                # call-flow change). clutch_tags grants are idempotent by
                # design (maybe_grant_clutch_tags never re-grants or
                # duplicates). Post-game emails go out in the body's last
                # step, so no later failure can orphan them. In-body
                # best-effort blocks (stars/media/emails) that fail on their
                # own never trigger this rollback by design.
                self._rollback_game_result_snapshots(
                    home_team, away_team, _ABSENT, _MISSING, _standings_snap,
                    _teamrec_snap, _statline_snap, _starattr_snap,
                    _media_snap, _newslog_snap, _newsstories_snap,
                    _gameresults_snap, _rbd_snap, _rbm_snap, _recent_snap,
                    _grudge_snap)
                import traceback as _tb_psr
                print(f"CRITICAL: _process_single_game_result failed; "
                      f"standings/stats rolled back for "
                      f"{getattr(home_team, 'team_name', '?')} vs "
                      f"{getattr(away_team, 'team_name', '?')} on "
                      f"{game_date}: {_psr_e}")
                _tb_psr.print_exc()
                raise

    def _snapshot_game_result_state(self, game_date, home_team, away_team, notable_events, preseason):
        """Snapshot all mutable state the result body can touch.

        Pure move from _process_single_game_result (R21 chunk 4): normalizes notable_events, then snapshots standings
        rows, team records, player stat sheets, three-star attributes,
        media/news append-lists, the game-result index and the grudge set.
        Returns (notable_events, _ABSENT, _MISSING, <12 snapshots>).
        """
        if notable_events is None:
            notable_events = []
        else:
            notable_events = [e for e in notable_events
                              if isinstance(e, dict)]

        # Snapshot everything the body below can mutate. If anything fails,
        # the except restores every snapshot in place and re-raises, so
        # the game is left in a clean re-processable state -- never a
        # partial write (standings up, stats lost) that re-processing
        # would double-count.
        #
        # Covered: league.standings rows (a body-created phantom row is
        # deleted, not kept); the Team record mirrors; every rostered
        # player's season stat sheet; the three-star player attributes
        # stars.record_game_stars bumps (game_stars, playoff_stars,
        # game7_stars, career_moments -- these live on the Player, not
        # the stat sheet); media_system.media_events; news_log + the
        # news_stories mirror; _record_game_result's game_results append,
        # date/matchup index entries, and team.recent_results; and
        # _grudge_marketed membership.
        # The append-list/set snapshots below are unconditional:
        # _record_game_result, media, news and grudge grading also run
        # for preseason games, while standings/records/stat sheets/star
        # attributes never change there.
        _ABSENT = object()  # standings-row absent marker (phantom-row fix)
        _MISSING = object()  # player-attr absent marker (star-attr fix)
        _standings_snap = {}
        _teamrec_snap = {}
        _statline_snap = {}
        _starattr_snap = {}
        if not preseason:
            for _st in (home_team, away_team):
                _srow = self.league.standings.get(_st.team_name, _ABSENT)
                if _srow is _ABSENT:
                    # No row pre-call: if the body creates one via the
                    # ensure-exists block, the rollback must delete it --
                    # otherwise the phantom row survives and a re-process
                    # double-counts the standings.
                    _standings_snap[_st.team_name] = _ABSENT
                elif isinstance(_srow, dict):
                    _standings_snap[_st.team_name] = dict(_srow)
                _teamrec_snap[_st.team_name] = {
                    a: getattr(_st, a, 0) for a in (
                        "wins", "losses", "ties", "ot_losses",
                        "games_played", "win_streak",
                        "longest_win_streak", "goals_for",
                        "goals_against")}
            for _st in (home_team, away_team):
                for _pl in getattr(_st, 'roster', []) or []:
                    _pso = getattr(_pl, 'stats', None)
                    if _pso is not None:
                        try:
                            _statline_snap[id(_pl)] = (
                                _pso, dict(vars(_pso)))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                    # Three-star counters live on the Player, not the stat
                    # sheet -- and record_game_stars bumps them even for
                    # players without a stat object -- so they get their
                    # own snapshot (dict/list copied, scalars as-is, with
                    # an absent marker so a body-created attr is deleted
                    # on rollback rather than left behind).
                    try:
                        _sattrs = {}
                        for _an in ("game_stars", "playoff_stars",
                                    "game7_stars", "career_moments"):
                            _v = getattr(_pl, _an, _MISSING)
                            if _v is _MISSING:
                                _sattrs[_an] = (False, None)
                            elif isinstance(_v, dict):
                                _sattrs[_an] = (True, dict(_v))
                            elif isinstance(_v, list):
                                _sattrs[_an] = (True, list(_v))
                            else:
                                _sattrs[_an] = (True, _v)
                        _starattr_snap[id(_pl)] = (_pl, _sattrs)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
        # -- append-list / set snapshots (preseason included; see above) --
        _media_snap = None
        try:
            _ms = getattr(self, 'media_system', None)
            _me = getattr(_ms, 'media_events', None)
            if _ms is not None and isinstance(_me, list):
                _media_snap = (_me, len(_me))
        except Exception:
            _media_snap = None
        _newslog_snap = None
        try:
            _nl = getattr(self, 'news_log', None)
            if isinstance(_nl, list):
                # Full copy, not just a length: add_news front-trims the
                # log at NEWS_LOG_CAP, so a length alone cannot restore
                # the evicted head on rollback (same shape as the
                # news_stories mirror hole this backstop already fixed).
                _newslog_snap = (True, _nl, list(_nl))
            else:
                _newslog_snap = (False, None, None)
        except Exception:
            _newslog_snap = None
        _newsstories_snap = None
        try:
            _gm_ns = getattr(self, 'game_manager', None)
            _nst = getattr(_gm_ns, 'news_stories', None)
            if isinstance(_nst, list):
                # Full copy, not just a length: add_news front-trims the
                # mirror at NEWS_LOG_CAP, so a length alone cannot
                # restore the evicted head on rollback.
                _newsstories_snap = (True, _nst, list(_nst))
            else:
                _newsstories_snap = (False, None, None)
        except Exception:
            _newsstories_snap = None
        _gameresults_snap = None
        _rbd_snap = None
        _rbm_snap = None
        try:
            _grl = getattr(self, 'game_results', None)
            if isinstance(_grl, list):
                _gameresults_snap = (_grl, len(_grl))
            _rby_date = getattr(self, '_results_by_date', None)
            _rby_match = getattr(self, '_results_by_matchup', None)
            _idx_on = (isinstance(_grl, list)
                       and isinstance(_rby_date, dict)
                       and isinstance(_rby_match, dict)
                       and getattr(self, '_results_index_src', None)
                       is _grl)
            if _idx_on:
                _rkey = self._result_date_key(game_date)
                _blen = None
                if _rkey is not None:
                    _bkt = _rby_date.get(_rkey)
                    if isinstance(_bkt, list):
                        _blen = len(_bkt)
                # _blen None: no bucket pre-call, the body may create one.
                _rbd_snap = (_rkey, _blen)
                _mkey = (_rkey, id(home_team), id(away_team))
                if _mkey in _rby_match:
                    _rbm_snap = (_mkey, True, _rby_match[_mkey])
                else:
                    _rbm_snap = (_mkey, False, None)
        except Exception:
            _gameresults_snap = None
            _rbd_snap = None
            _rbm_snap = None
        _recent_snap = {}
        try:
            for _st in (home_team, away_team):
                try:
                    _rr = getattr(_st, 'recent_results', None)
                    _recent_snap[getattr(_st, 'team_name', None)] = (
                        _st, _rr if isinstance(_rr, list) else None,
                        # Full copy, not just a length:
                        # _record_game_result front-trims at 30 entries
                        # (del rr[:-30]), so a length alone cannot
                        # restore the evicted head on rollback once a
                        # team has 30 entries.
                        list(_rr) if isinstance(_rr, list) else None)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _recent_snap = {}
        _grudge_snap = None
        try:
            _gmset = getattr(self, '_grudge_marketed', None)
            if isinstance(_gmset, set):
                _gkey = (getattr(home_team, 'team_name', None),
                         getattr(away_team, 'team_name', None),
                         str(game_date))
                _grudge_snap = (_gmset, _gkey, _gkey in _gmset)
        except Exception:
            _grudge_snap = None
        return (notable_events, _ABSENT, _MISSING, _standings_snap,
                _teamrec_snap, _statline_snap, _starattr_snap, _media_snap,
                _newslog_snap, _newsstories_snap, _gameresults_snap, _rbd_snap,
                _rbm_snap, _recent_snap, _grudge_snap)

    def _apply_game_result_body(self, game_date, home_team, away_team,
                                  winner, loser, scores, events,
                                  notable_events, sim_engine,
                                  stats_from_events, preseason):
        """Apply the body of a single game result (R21 split).

        Pure move of the outer try body out of
        _process_single_game_result: standings update / OT detection /
        grudge grading / team record sync / game_result dict build /
        TOI-fatigue snapshot / _record_game_result / three stars / media
        system / _apply_stats_from_events call / _def_roll strip /
        user-team news + post-game emails. All writes are in-place;
        no return value.
        """
        home_score, away_score = scores

        # Detect OT vs shootout (OTL point; RW/ROW split: regulation
        # win = RW+ROW, OT win = ROW, SO win = W only).  Engines
        # flag it directly (bulk went_to_overtime/went_to_shootout,
        # spatial period 4/5 + _so_winner); notable_events period
        # is unreliable here.
        try:
            _period = int(getattr(sim_engine, 'period', 3) or 3) \
                if sim_engine is not None else 3
            went_to_so = bool(sim_engine is not None and (
                getattr(sim_engine, 'went_to_shootout', False)
                or getattr(sim_engine, '_so_winner', None)
                or _period >= 5))
            went_to_ot = bool(sim_engine is not None and (
                getattr(sim_engine, 'went_to_overtime', False)
                or _period > 3))
        except Exception:
            went_to_ot = went_to_so = False

        # Grudge-week report card: marketed hard and fizzled gets called out.
        try:
            _ufights = 0
            if sim_engine is not None:
                _ufights = int(getattr(sim_engine, "_fights_total", 0) or 0)
            self._grudge_week_grade(game_date, home_team, away_team,
                                    home_score, away_score, went_to_ot,
                                    fights=_ufights)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Winner gets 2 points (regular season only -- preseason
        # exhibitions never touch the table).  RW/ROW book with it.
        if not preseason:
            self._book_standings(winner, loser, overtime=went_to_ot,
                                 shootout=went_to_so)

            # Sync the Team objects too (the dashboard, standings window,
            # and season-review builder read team.wins/losses/ot_losses/
            # games_played/goals_for/goals_against -- not league.standings).
            # The canonical Team.update_record() keeps streaks consistent.
            try:
                _wl, _ll = (home_team, away_team) if winner == home_team \
                    else (away_team, home_team)
                _wl.update_record("WIN")
                _ll.update_record("LOSS", overtime=went_to_ot)
                home_team.goals_for = getattr(home_team, 'goals_for', 0) + home_score
                home_team.goals_against = getattr(home_team, 'goals_against', 0) + away_score
                away_team.goals_for = getattr(away_team, 'goals_for', 0) + away_score
                away_team.goals_against = getattr(away_team, 'goals_against', 0) + home_score
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

        # Store game result for later viewing
        player_ratings = self._calculate_player_ratings(getattr(sim_engine, 'stats', {}), events)
        game_stats = getattr(sim_engine, 'game_stats', None) or {}
        game_result_team_stats = None
        game_result_team_stats = self._build_game_stats_fallback(
            sim_engine, home_team, away_team, stats_from_events, game_stats)
        game_result = {
            'date': game_date,
            'home_team': home_team,
            'away_team': away_team,
            'home_score': home_score,
            'away_score': away_score,
            'winner': winner,
            'events': events,
            'notable_events': notable_events,
            'player_ratings': player_ratings,
            'event_log': getattr(sim_engine, 'event_log', []),  # Add event log for game viewer
            'game_stats': game_stats,  # Per-player game stats (g/a/shots/...), normalized
            # Per-team game stats: AdvGS has none of its own, so use the
            # aggregates built from the flattened per-player stats above.
            'team_stats': (game_result_team_stats
                           if game_result_team_stats
                           else getattr(sim_engine, 'team_stats', {})),
            # OT/SO flags from the engine (above), not notable_events
            # period -- RW/ROW derivation reads these flags.
            'overtime': bool(went_to_ot),
            'shootout': bool(went_to_so),
            'preseason': bool(preseason),
            # Post-game Lines tab: the combos actually dressed (Muck 2026-10-02).
            'lines': self._snapshot_game_lines(home_team, away_team),
            # Item 6 tactical why-report inputs: which generator ran
            # and its line-pair matchup attribution.
            'generator': {"SpatialHockeySim": "spatial",
                          "GameSim": "full",
                          "AdvancedGameSim": "quick"}.get(
                              type(sim_engine).__name__,
                              type(sim_engine).__name__),
            'matchup_rows': _matchup_rows_of(sim_engine),
        }
        try:
            import tactical_report as _tr_det
            game_result['tactical_report'] = _tr_det.report_from_sim(
                sim_engine, home_team, away_team,
                focus_name=getattr(getattr(self, 'user_team', None),
                                   'team_name', None),
                date=game_date)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # NEW-A6: per-game TOI + fatigue snapshots from the sim that ran
        # the game (integration read; missing data stays missing).
        try:
            _toi, _fat = self._snapshot_game_toi_fatigue(
                sim_engine, home_team, away_team)
            game_result['player_toi'] = _toi
            game_result['player_fatigue'] = _fat
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        self._record_game_result(game_result)

        # Three stars of the game (NHL media criteria) -- stamped on the
        # result and recorded onto the players. Preseason names no stars.
        try:
            import stars as _stars_mod
            _stars_mod.record_game_stars(game_result, home_team, away_team,
                                        preseason=preseason,
                                        game_date=game_date)
        except Exception as _se:
            print(f"Three-stars error (non-fatal): {_se}")

        # Generate media events for the game (if media system enabled).
        # Best-effort: a plugin failure must never abort (or partially
        # roll back) an already-decided game.
        if hasattr(self, 'media_system') and self.media_system:
            try:
                self.media_system.process_game_result(game_result)
            except Exception as _ms_e:
                print(f"Media system error (non-fatal, game kept): {_ms_e}")

        # Update player stats from game events
        # Records: goals, assists, shots, saves, PIM
        # (Skipped when the sim engine already updated player.stats itself.)
        self._apply_stats_from_events(
            notable_events, home_team, away_team, sim_engine,
            stats_from_events, game_stats, winner, home_score,
            away_score, preseason, went_ot=bool(went_to_ot))

        # Strip the internal _def_roll bookkeeping (used above to sync
        # season totals with the per-game box score) before storing.
        try:
            for _gs in game_stats.values():
                if isinstance(_gs, dict):
                    _gs.pop("_def_roll", None)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Update news log for user team games
        if self.user_team in (home_team, away_team):
            opponent = away_team if self.user_team == home_team else home_team
            result = "won" if (winner == self.user_team) else "lost"
            # Format score from user team perspective (user score first)
            if self.user_team == home_team:
                user_score = home_score
                opp_score = away_score
            else:
                user_score = away_score
                opp_score = home_score

            self.add_news(f"Your team {result} {user_score}-{opp_score} against {opponent.team_name}.")

            # Generate post-game emails for user team games
            # Post-game emails are best-effort: a failure here must never
            # unwind an already-recorded game.
            try:
                self._generate_post_game_emails(game_result, opponent, result, user_score, opp_score, notable_events)
            except Exception as _pge_e:
                print(f"Post-game emails error (non-fatal, game kept): {_pge_e}")

    def _rollback_game_result_snapshots(self, home_team, away_team,
                                          _ABSENT, _MISSING,
                                          _standings_snap, _teamrec_snap,
                                          _statline_snap, _starattr_snap,
                                          _media_snap, _newslog_snap,
                                          _newsstories_snap,
                                          _gameresults_snap, _rbd_snap,
                                          _rbm_snap, _recent_snap,
                                          _grudge_snap):
        """Roll back game-result mutations in place (R21 split)."""
        try:
            for _tn, _srow in _standings_snap.items():
                if _srow is _ABSENT:
                    # Phantom row: the body created it via the
                    # ensure-exists block; delete it so a re-process
                    # starts from no row (never double-counts).
                    try:
                        if isinstance(
                                self.league.standings.get(_tn), dict):
                            del self.league.standings[_tn]
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                elif isinstance(_srow, dict):
                    _live = self.league.standings.get(_tn)
                    if isinstance(_live, dict):
                        _live.clear()
                        _live.update(_srow)
            for _tn, _rec in _teamrec_snap.items():
                _tm = (home_team if
                       getattr(home_team, 'team_name', None) == _tn
                       else away_team)
                for _a, _v in _rec.items():
                    try:
                        setattr(_tm, _a, _v)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            for _pso, _sv in _statline_snap.values():
                try:
                    vars(_pso).clear()
                    vars(_pso).update(_sv)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            for _pl, _sattrs in _starattr_snap.values():
                for _an, (_present, _val) in _sattrs.items():
                    try:
                        if not _present:
                            # Created by the failed body: remove it.
                            try:
                                delattr(_pl, _an)
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        else:
                            _cur = getattr(_pl, _an, _MISSING)
                            if isinstance(_val, dict) and isinstance(
                                    _cur, dict):
                                _cur.clear()
                                _cur.update(_val)
                            elif isinstance(_val, list) and isinstance(
                                    _cur, list):
                                _cur[:] = _val
                            else:
                                setattr(_pl, _an, _val)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            if _media_snap is not None:
                try:
                    _me, _melen = _media_snap
                    _ms_live = getattr(self, 'media_system', None)
                    _me_live = getattr(_ms_live, 'media_events', None)
                    if not isinstance(_me_live, list):
                        _me_live = _me
                    del _me_live[_melen:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _newslog_snap is not None:
                try:
                    _nl_had, _nl, _nl_copy = _newslog_snap
                    _nl_live = getattr(self, 'news_log', None)
                    if _nl_had and isinstance(_nl_live, list):
                        # Slice-restore, not length-truncate: the
                        # failed body may have front-trimmed the log
                        # at NEWS_LOG_CAP, so a length alone cannot
                        # restore the evicted head. Slice assignment
                        # keeps the list's object identity for
                        # aliases.
                        _nl_live[:] = _nl_copy
                    elif not _nl_had:
                        # The failed body created the log: remove it
                        # so no phantom list survives.
                        try:
                            if isinstance(getattr(
                                    self, 'news_log', None), list):
                                delattr(self, 'news_log')
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _newsstories_snap is not None:
                try:
                    _ns_had, _nst, _ns_copy = _newsstories_snap
                    _gm_live = getattr(self, 'game_manager', None)
                    _nst_live = getattr(
                        _gm_live, 'news_stories', None)
                    if _ns_had and isinstance(_nst_live, list):
                        _nst_live[:] = _ns_copy
                    elif not _ns_had and _gm_live is not None:
                        # The failed body created the mirror: remove
                        # it so no phantom list survives.
                        try:
                            if isinstance(getattr(
                                    _gm_live, 'news_stories', None),
                                    list):
                                delattr(_gm_live, 'news_stories')
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _gameresults_snap is not None:
                try:
                    _grl, _grlen = _gameresults_snap
                    _grl_live = getattr(self, 'game_results', None)
                    if not isinstance(_grl_live, list):
                        _grl_live = _grl
                    del _grl_live[_grlen:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _rbd_snap is not None:
                try:
                    _rbk, _rblen = _rbd_snap
                    _rbd_live = getattr(
                        self, '_results_by_date', None)
                    if isinstance(_rbd_live, dict) \
                            and _rbk is not None:
                        if _rblen is None:
                            # No bucket pre-call: drop the body-made one.
                            _rbd_live.pop(_rbk, None)
                        else:
                            _bkt_live = _rbd_live.get(_rbk)
                            if isinstance(_bkt_live, list):
                                del _bkt_live[_rblen:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _rbm_snap is not None:
                try:
                    _mbk, _mb_had, _mb_old = _rbm_snap
                    _rbm_live = getattr(
                        self, '_results_by_matchup', None)
                    if isinstance(_rbm_live, dict):
                        if _mb_had:
                            _rbm_live[_mbk] = _mb_old
                        else:
                            _rbm_live.pop(_mbk, None)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            for _tn, _rrt in _recent_snap.items():
                try:
                    _tm, _rr, _rrcopy = _rrt
                    _rr_live = getattr(_tm, 'recent_results', None)
                    if _rr is None:
                        # No list pre-call: drop any list the body made.
                        if isinstance(_rr_live, list):
                            try:
                                delattr(_tm, 'recent_results')
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                    elif isinstance(_rr_live, list):
                        # Slice-restore, not length-truncate: the
                        # failed body may have front-trimmed at 30
                        # entries, so a length alone cannot restore
                        # the evicted head. Slice assignment keeps
                        # the list's object identity for aliases.
                        _rr_live[:] = _rrcopy
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            if _grudge_snap is not None:
                try:
                    _gs, _gk, _ghad = _grudge_snap
                    _gs_live = getattr(self, '_grudge_marketed', None)
                    if _gs_live is _gs and isinstance(_gs_live, set):
                        if _ghad:
                            _gs_live.add(_gk)
                        else:
                            _gs_live.discard(_gk)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)


    def _build_game_stats_fallback(self, sim_engine, home_team, away_team,
                                     stats_from_events, game_stats):
        """Build per-game stats when the sim engine left none (R21 split).

        Pure move of the AdvGS flatten / defensive-roll / faceoff / team-
        aggregate / GAP-001 flush block out of _process_single_game_result.
        Mutates the passed game_stats dict in place; returns
        game_result_team_stats.
        """
        game_result_team_stats = None
        if not game_stats:
            # AdvancedGameSim keeps per-game stats as {team_name: {pid: {...}}};
            # flatten to the {pid: {...}} shape the box score expects.
            by_id = {}
            for _tm in (home_team, away_team):
                for _p in getattr(_tm, 'roster', []) or []:
                    by_id[_p.id] = _p
            for _tn, _pmap in (getattr(sim_engine, 'stats', {}) or {}).items():
                if not isinstance(_pmap, dict):
                    continue
                for _pid, _st in _pmap.items():
                    if not isinstance(_st, dict) or _pid not in by_id:
                        continue
                    # Defensive record: the shared attribute-driven roll --
                    # the same single decision GameSim applies live, so a
                    # quick-simmed game leaves the same statistical trail.
                    # Rolled ONCE here; the values below feed both the
                    # per-game box score and (below, under stats_from_events)
                    # the season totals, so the two always agree. Goalies
                    # are skipped like GameSim's end-of-game roll.
                    try:
                        from game_classes import roll_defensive_game_stats as _rdg
                        _pos = getattr(getattr(by_id[_pid], "primary_position",
                                                None), "name", "")
                        if _pos == "GOALIE":
                            _dh, _dt, _db = 0, 0, 0
                        else:
                            _dh, _dt, _db = _rdg(by_id[_pid])
                    except Exception:
                        _dh, _dt, _db = 0, 0, 0
                    game_stats[_pid] = {
                        'player': by_id[_pid],
                        'g': _st.get('goals', 0), 'a': _st.get('assists', 0),
                        'shots_on_goal': _st.get('shots_on_goal', 0),  # attempts != SOG; absent key = 0 on goal (SIM TRUTH)
                        'saves': _st.get('saves', 0),
                        'shots_against': 0,  # derived in the box score
                        'goals_against': 0,
                        'hits': _dh,
                        'blocked_shots': _db,
                        'takeaways': _dt,
                        'giveaways': 0,
                        'faceoffs_won': 0,   # filled by the faceoff roll below
                        'faceoffs_lost': 0,
                        'plus_minus': _st.get('plus_minus', 0),
                        'penalties_in_minutes': 2 * int(
                            _st.get('penalties', 0) or 0),
                        '_def_roll': (_dh, _dt, _db),
                    }
            # Faceoffs: the shared per-game model (GameSim resolves them
            # live; the quick path was leaving zeros). Writes per-player
            # won/lost into the game_stats built above.
            try:
                from game_classes import roll_faceoff_game_stats as _rfo
                _fo_home, _fo_away = _rfo(home_team.roster, away_team.roster)
                for _fo_map in (_fo_home, _fo_away):
                    for _fpid, (_fw, _fl) in _fo_map.items():
                        if _fpid in game_stats:
                            game_stats[_fpid]['faceoffs_won'] = _fw
                            game_stats[_fpid]['faceoffs_lost'] = _fl
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Team aggregates for the box-score team-stats section
            # (AdvGS has no team_stats of its own).
            try:
                _team_agg = {}
                for _pid, _gs in game_stats.items():
                    _pl = _gs.get('player')
                    _tnm = getattr(_pl, 'team_name', None)
                    if not _tnm:
                        continue
                    _ag = _team_agg.setdefault(_tnm, {
                        'hits': 0, 'blocked_shots': 0, 'takeaways': 0,
                        'giveaways': 0, 'faceoffs_won': 0, 'shots': 0,
                    })
                    _ag['hits'] += _gs.get('hits', 0)
                    _ag['blocked_shots'] += _gs.get('blocked_shots', 0)
                    _ag['takeaways'] += _gs.get('takeaways', 0)
                    _ag['giveaways'] += _gs.get('giveaways', 0)
                    _ag['faceoffs_won'] += _gs.get('faceoffs_won', 0)
                    _ag['shots'] += _gs.get('shots_on_goal', 0)
                if _team_agg:
                    game_result_team_stats = dict(_team_agg)
                else:
                    game_result_team_stats = None
            except Exception:
                game_result_team_stats = None
            # GAP-001 (parity): the AdvGS records chance grades per game in
            # sim.stats but never flushed them to season stats. Mirror the
            # GameSim finalization flush so both engines feed the analytics
            # integration's per-player aggregates. This block only runs for
            # the AdvGS shape (GameSim has game_stats and skips it); the
            # stats_from_events guard keeps preseason exhibitions and the
            # GameSim path (already flushed in its finalization) from
            # double-counting.
            if stats_from_events:
                try:
                    for _tn, _pmap in (getattr(sim_engine, 'stats', {}) or {}).items():
                        if not isinstance(_pmap, dict):
                            continue
                        for _pid, _st in _pmap.items():
                            if not isinstance(_st, dict) or _pid not in by_id:
                                continue
                            _pl = by_id[_pid]
                            try:
                                if getattr(getattr(_pl, 'primary_position', None), 'name', '') == 'GOALIE':
                                    continue
                                for _g in ('a', 'b', 'c'):
                                    _sk = f'grade_{_g}_shots'
                                    _gk = f'grade_{_g}_goals'
                                    setattr(_pl.stats, _sk,
                                            (getattr(_pl.stats, _sk, 0) or 0) + (_st.get(_sk, 0) or 0))
                                    setattr(_pl.stats, _gk,
                                            (getattr(_pl.stats, _gk, 0) or 0) + (_st.get(_gk, 0) or 0))
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        return game_result_team_stats

    def _apply_stats_from_events(self, notable_events, home_team, away_team,
                                   sim_engine, stats_from_events, game_stats,
                                   winner, home_score, away_score, preseason,
                                   went_ot=False):
        """Apply event-derived player stats (R21 split).

        Pure move of the two `if stats_from_events:` blocks out of
        _process_single_game_result (player stats from events, then games
        played / goalie decisions / defensive sync / goalie saves).
        All writes are in-place player.stats mutations; no return value.
        """
        if stats_from_events:
            # Build roster lookups for assist selection
            home_roster = {p.id: p for p in home_team.roster}
            away_roster = {p.id: p for p in away_team.roster}

            # Identify starting goalies for save tracking
            def get_starting_goalie(team):
                # Actual starter: lineup G1 when eligible, else best
                # eligible goalie. Roster order credited injured
                # starters and never let a returning #1 reclaim.
                def _elig(p):
                    return (not getattr(p, 'is_injured', False)
                            and not (getattr(p, 'suspension_games_remaining', 0) or 0)
                            and str(getattr(p, 'ir_status', 'None') or 'None')
                            not in ('IR', 'LTIR'))
                goalies = [p for p in team.roster
                           if getattr(p, 'primary_position', None)
                           and p.primary_position.name == "GOALIE"
                           and _elig(p)]
                # Designated G1 is credited -- no +3 OVR override.
                # The old "healthy clear #1 reclaims" rule credited
                # saves/decisions to a goalie who never played when
                # the GM designated a weaker starter (the engines
                # dressed G1; the ledger dressed the best).  Any
                # spelling, any primary position (skater in net is
                # the designation), hard eligibility only.
                try:
                    from position_training import designated_goalie as _dg
                    _g1 = _dg(getattr(team, 'lineup', None))
                except Exception:
                    _g1 = None
                if _g1 is not None:
                    _g1 = next((p for p in team.roster
                                if getattr(p, 'id', None)
                                == getattr(_g1, 'id', None)), None)
                    if _g1 is not None and _elig(_g1) \
                            and not getattr(_g1, 'on_waivers', False) \
                            and not getattr(_g1, 'season_ineligible',
                                            False):
                        return _g1
                if not goalies:
                    return None
                return max(goalies, key=lambda p: p.overall_rating())

            home_goalie = get_starting_goalie(home_team)
            away_goalie = get_starting_goalie(away_team)

            for event in notable_events:
                event_type = event.get('event')
                player = event.get('player')
                team_name = event.get('team')

                # A stat line needs a real player object with a stat
                # sheet; anything else is uninterpretable data, not a
                # reason to abort the whole game.
                if not player or getattr(player, 'stats', None) is None:
                    continue

                if event_type == 'Goal':
                    # Scorer gets goal + shot
                    player.stats.goals += 1
                    player.stats.shots += 1

                    # Assists: up to 2 teammates, selected by the SHARED
                    # attribute-weighted decision (mesh_system.assist_weight)
                    # -- the same call both engines make. BUG-023: the old
                    # filter checked .name != "G" but the enum member name is
                    # "GOALIE" ("G" is the value), so goalies were never
                    # excluded; and uniform random.sample bypassed the entire
                    # multi-attribute assist rework for user-team games
                    # (backup goalie at 8 assists in October S1).
                    team_roster = home_roster if team_name == home_team.team_name else away_roster
                    potential_assisters = [
                        p for p in team_roster.values()
                        if p.id != player.id
                        and getattr(p, 'primary_position', None)
                        and p.primary_position.name != "GOALIE"
                    ]
                    # P2 (scoring calibration 2026-09-29): trust the sim's
                    # own attribute-weighted assist ledger when the Goal
                    # event carries one -- this is the same single source of
                    # truth the box score uses, so the season log agrees with
                    # it and star playmakers are no longer diluted by a
                    # uniform re-roll. Legacy events without an assist ledger
                    # fall back to the BUG-023 attribute-weighted re-roll
                    # (never uniform, never goalies) at the P1 rate so the
                    # user's team credits assists at league intensity.
                    event_assists = event.get('assists', None)
                    # Only a real list/tuple ledger is trustworthy; a
                    # malformed ledger falls back to the re-roll below.
                    if isinstance(event_assists, (list, tuple)):
                        for assister in event_assists:
                            pos_name = getattr(getattr(assister, 'primary_position', None), 'name', '')
                            if (assister is not None
                                    and getattr(assister, 'id', None) != player.id
                                    and pos_name not in ("GOALIE", "G")
                                    and getattr(assister, 'stats', None) is not None):
                                assister.stats.assists += 1
                    else:
                        num_assists = random.choices([2, 1, 0], weights=[0.68, 0.30, 0.02])[0]
                        if potential_assisters and num_assists > 0:
                            try:
                                from mesh_system import assist_weight as _aw_ev
                                _tm_ev = home_team if team_name == home_team.team_name else away_team
                                _ws = [max(0.05, _aw_ev(p, player, _tm_ev))
                                       for p in potential_assisters]
                                assisters = []
                                _pool = list(potential_assisters)
                                _wp = list(_ws)
                                for _ in range(min(num_assists, len(_pool))):
                                    _pick = random.choices(_pool, weights=_wp, k=1)[0]
                                    _i = _pool.index(_pick)
                                    assisters.append(_pick)
                                    del _pool[_i]
                                    del _wp[_i]
                            except Exception:
                                assisters = random.sample(potential_assisters, min(num_assists, len(potential_assisters)))
                            for assister in assisters:
                                assister.stats.assists += 1

                    # Opposing goalie: shot against (goal counts as shot faced, not a save)
                    opp_goalie = away_goalie if team_name == home_team.team_name else home_goalie
                    if opp_goalie:
                        opp_goalie.stats.shots_against += 1
                        opp_goalie.stats.goals_against += 1

                elif event_type == 'Shootout Goal':
                    # NHL rule: shootout goals don't count in player stats
                    pass

                elif event_type == 'Shot':
                    # Shooter gets a shot on goal
                    player.stats.shots += 1
                    # Opposing goalie gets a save + shot against
                    opp_goalie = away_goalie if team_name == home_team.team_name else home_goalie
                    if opp_goalie:
                        opp_goalie.stats.saves += 1
                        opp_goalie.stats.shots_against += 1

                elif event_type == 'Penalty':
                    # Standard minor penalty: 2 PIM
                    player.stats.penalties += 1
                    player.stats.penalties_in_minutes += 2

        # Games played: all roster players get credit -- but only when stats
        # are derived from events (quick sim). GameSim already credited GP
        # to dressed players itself; running this too would double-count.
        if stats_from_events:
            # (In real NHL only dressed players get GP, but sim doesn't track scratches)
            for team in [home_team, away_team]:
                for player in team.roster:
                    player.stats.games_played += 1
            # Goalie decisions: the events path credits goals/saves above
            # but not W/L/SO. GameSim and the lightweight path credit them,
            # so do it here too -- monthly awards and the record book must
            # see the same numbers on every sim path.
            if not preseason:
                for _team, _opp_score, _won in (
                        (home_team, away_score, winner is home_team),
                        (away_team, home_score, winner is away_team)):
                    _g = get_starting_goalie(_team)
                    if _g is None:
                        continue
                    from game_classes import (
                        record_goalie_decision as _rgd_ev)
                    _rgd_ev(_g.stats, _won, went_ot=bool(went_ot))
                    _g.stats.minutes_played = float(
                        getattr(_g.stats, 'minutes_played', 0.0) or 0.0) \
                        + (65.0 if went_ot else 60.0)
                    if _opp_score == 0:
                        _g.stats.shutouts += 1
            # Defensive record: the per-game roll already happened once in
            # the flattening above (stored as _def_roll on each game_stats
            # entry) -- reuse those exact values so the season totals agree
            # with the box score. Fall back to a fresh shared roll only if
            # the flattening didn't run (shouldn't happen on this path).
            try:
                from game_classes import roll_defensive_game_stats as _rdg
                for team in [home_team, away_team]:
                    for player in team.roster:
                        try:
                            if getattr(getattr(player, "primary_position",
                                               None), "name", "") == "GOALIE":
                                continue
                            _gs = game_stats.get(getattr(player, "id", None), {})
                            _roll = _gs.get("_def_roll") if isinstance(_gs, dict) else None
                            if _roll is None:
                                _roll = _rdg(player)
                            _h, _t, _b = _roll
                            player.stats.hits += _h
                            player.stats.takeaways += _t
                            player.stats.blocked_shots += _b
                        except Exception:
                            continue
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Plus/minus + flat-field mirrors: AdvGS credits on-ice
            # skaters in sim.stats (EV/SH only); flush to season stats
            # and sync player.plus_minus/penalty_minutes (PIM already
            # landed via Penalty events above).
            try:
                from game_classes import sync_player_stat_mirrors as _sync2
                _by_id2 = {}
                for _tm2 in (home_team, away_team):
                    for _p2 in getattr(_tm2, 'roster', []) or []:
                        _by_id2[_p2.id] = _p2
                for _tn2, _pmap2 in (getattr(sim_engine, 'stats', {})
                                     or {}).items():
                    if not isinstance(_pmap2, dict):
                        continue
                    for _pid2, _st2 in _pmap2.items():
                        _pl2 = _by_id2.get(_pid2)
                        if _pl2 is None or not isinstance(_st2, dict):
                            continue
                        _pl2.stats.plus_minus = int(
                            getattr(_pl2.stats, 'plus_minus', 0) or 0) \
                            + int(_st2.get('plus_minus', 0) or 0)
                for _pl2 in _by_id2.values():
                    _sync2(_pl2)
            except Exception as _pme2:
                print(f"AdvGS plus/minus flush failed: {_pme2}")
            # Goalie saves: quick-sim notable_events carry goals only
            # ('Shot' save events never make the notable list), so derive
            # saves from the engine's full event log, whose SHOT entries
            # carry a result. Shootout attempts never log SHOT entries,
            # so no shootout contamination by construction.
            try:
                for _le in getattr(sim_engine, 'event_log', []) or []:
                    if not isinstance(_le, dict) or _le.get('type') != 'SHOT':
                        continue
                    _det = _le.get('details') or {}
                    if _det.get('result') != 'SAVE':
                        continue
                    _shooter = home_roster.get(_det.get('shooter_id'))
                    _opp = away_goalie if _shooter is not None else home_goalie
                    if _shooter is None:
                        _shooter = away_roster.get(_det.get('shooter_id'))
                        _opp = home_goalie
                    if _shooter is None or _opp is None:
                        continue
                    _opp.stats.saves += 1
                    _opp.stats.shots_against += 1
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Recompute GAA/SV% + flat mirrors (events path wrote raw
            # saves/GA only; derived stats stayed 0.00).
            try:
                from game_classes import sync_player_stat_mirrors as _sync_ev
                for _g in (home_goalie, away_goalie):
                    if _g is not None:
                        _g.stats._update_goalie_stats()
                        _sync_ev(_g)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)


    def _process_training_programs(self):
            """Run one weekly session for each active Development-Center program.

            Programs live on game_manager.training_programs (persisted in saves)
            and are keyed to the GAME date, not the wall clock. The module-level
            ACTIVE_TRAINING_PROGRAMS registry is kept as a mirror for the
            Development Center window.
            """
            try:
                PracticeEngine = importlib.import_module("enhanced_practice_system").PracticeEngine
                PracticeType = importlib.import_module("enhanced_practice_system").PracticeType
                ACTIVE_TRAINING_PROGRAMS = importlib.import_module("enhanced_practice_system").ACTIVE_TRAINING_PROGRAMS
                FOCUS_TO_PRACTICE_TYPE = importlib.import_module("enhanced_practice_system").FOCUS_TO_PRACTICE_TYPE
                INTENSITY_LABEL_TO_ENUM = importlib.import_module("enhanced_practice_system").INTENSITY_LABEL_TO_ENUM
                from datetime import date
            except Exception:
                return
            gm = getattr(self, 'game_manager', None)
            user_team = getattr(self, 'user_team', None) or (getattr(gm, 'user_team', None) if gm else None)
            if gm is None or not user_team:
                return
            league = (getattr(self, 'league', None)
                      or (getattr(gm, 'league', None) if gm else None))
            if not hasattr(gm, 'training_programs') or gm.training_programs is None:
                gm.training_programs = {}
            game_today = getattr(self, 'current_date', None) or date.today()

            # One-time adoption: programs assigned through the window registry
            # get stamped with the current game date so they run their full term.
            for pid, prog in list(ACTIVE_TRAINING_PROGRAMS.items()):
                if pid not in gm.training_programs:
                    adopted = dict(prog)
                    adopted['assigned'] = game_today
                    gm.training_programs[pid] = adopted

            engine = PracticeEngine()
            # Every club's programs run, not just the host's: a client GM's
            # training assignment lives in the same registry. (AI clubs never
            # write programs, so SP behavior is unchanged.)
            players = {}
            _teams_by_name = {}
            for _t in (getattr(league, 'teams', None) or []):
                try:
                    _teams_by_name[getattr(_t, 'team_name', '')] = _t
                    for roster_list in (_t.roster, _t.ahl_roster,
                                        _t.prospects):
                        for pl in roster_list or []:
                            players[getattr(pl, 'id', None)] = (pl, _t)
                except Exception:
                    continue
            expired = []
            for pid, prog in list(gm.training_programs.items()):
                assigned = prog.get('assigned')
                if isinstance(assigned, str):
                    try:
                        assigned = date.fromisoformat(assigned)
                    except Exception:
                        assigned = None
                if assigned is None or (game_today - assigned).days >= 30:
                    expired.append(pid)
                    continue
                _hit = players.get(pid)
                if not _hit:
                    continue
                player, _pteam = _hit
                # The drill is run by the player's own coaching staff, not
                # the host's -- fall back to the host club only for legacy
                # programs stamped without a team.
                _coach_team = (_teams_by_name.get(prog.get('team'))
                               or _pteam or user_team)
                ptype = FOCUS_TO_PRACTICE_TYPE.get(prog.get('focus'), PracticeType.SKATING)
                intensity = INTENSITY_LABEL_TO_ENUM.get(prog.get('intensity'))
                if intensity is None:
                    continue
                try:
                    can, _ = engine.can_practice(player, ptype, intensity)
                    if can and self._practice_gate(player)[0]:
                        # Team context: the real coaching staff runs the drill
                        # (who teaches it, archetype affinity, attitude, fit,
                        # system) instead of a flat trainer number.
                        engine.execute_practice(player, ptype, intensity, 60, 12,
                                                team=_coach_team)
                        self._stamp_practice(player)
                except Exception:
                    continue
            for pid in expired:
                gm.training_programs.pop(pid, None)
                ACTIVE_TRAINING_PROGRAMS.pop(pid, None)
            # Keep the window registry in sync for display purposes
            for pid, prog in gm.training_programs.items():
                ACTIVE_TRAINING_PROGRAMS[pid] = prog

    def _rebuild_result_index(self):
            """Full rebuild of the derived indexes from the current list."""
            by_date = {}
            by_matchup = {}
            for r in self.game_results:
                key = self._result_date_key(r.get('date'))
                if key is None:
                    continue
                by_date.setdefault(key, []).append(r)
                by_matchup[(key, id(r.get('home_team')),
                            id(r.get('away_team')))] = r
            self._results_by_date = by_date
            self._results_by_matchup = by_matchup
            self._results_index_src = self.game_results

    def _run_phase2_maintenance(self):
            """Run Phase 2 maintenance operations - optimized to reduce frequency"""
            try:
                # Memory optimization (every 30 days instead of 10 to reduce impact)
                if self.memory_optimizer and self.current_date.day % 30 == 0:
                    self.memory_optimizer.optimize_memory()

                # Database optimization (every 2 weeks instead of weekly)
                if self.db_manager and self.current_date.weekday() == 0 and self.current_date.day <= 7:  # First Monday of month
                    self.db_manager.optimize_performance()

                # Lazy loading cleanup (every 14 days instead of 5)
                if self.lazy_manager and self.current_date.day % 14 == 0:
                    self.lazy_manager.optimize_memory_usage()

            except Exception as e:
                print(f"Phase 2 maintenance error: {e}")

    def _simulate_game_with_pbp_visual(self, home_team, away_team,
                                           outdoor=None, coach_instruction=None):
            """Run the modern visual play-by-play window modally for a user game.

            Opens the live PBP viewer (rink + player bubbles driven by real sim
            events) and blocks the daily-sim loop until the game is watched to
            the final whistle and the window is closed. Returns the standard
            6-tuple (winner, loser, scores, events, notable_events, sim_engine)
            so the result processes exactly like any other sim.

            D1: coach_instruction is the user's explicit game-day call,
            forwarded to open_pbp_window (applied via the standard channel).
            """
            open_pbp_window = importlib.import_module("pbp_visual_sim").open_pbp_window

            # Deployment directive: same direction-cache fill as the batch path.
            try:
                from deployment_policy import set_team_direction as _set_tdir
                import trade_storylines as _ts
                _set_tdir({home_team.team_name: _ts.stance(self, home_team.team_name),
                           away_team.team_name: _ts.stance(self, away_team.team_name)})
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Adaptive Rivals: AI scouts the user and adjusts tactics for this game.
            # Reverts to base identity afterwards.
            _adapted_team = None
            _adapted_plan = []
            try:
                from adaptive_rivals import adapt_for_opponent
                user = getattr(self, 'user_team', None)
                user_name = user.team_name if user else None
                ai_team = None
                if home_team.team_name == user_name and away_team.team_name != user_name:
                    ai_team = away_team
                elif away_team.team_name == user_name and home_team.team_name != user_name:
                    ai_team = home_team
                if ai_team is not None and user is not None:
                    _adapted_plan = adapt_for_opponent(
                        ai_team, user, getattr(self, 'game_results', []))
                    _adapted_team = ai_team
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            holder = {}
            win_ref = {}

            def _on_done(sim):
                holder['sim'] = sim
                # Capture the played event stream (carries period info for OT detection)
                try:
                    holder['pbp_events'] = list(win_ref['win'].events)
                except Exception:
                    holder['pbp_events'] = []
                # Export shot chart to the career store (replayable evidence)
                try:
                    from shot_charts import ShotChartStore
                    viz = win_ref.get('win')
                    shotmap = getattr(viz, '_shotmap', []) if viz else []
                    if shotmap:
                        if not getattr(self, 'shot_chart_store', None):
                            self.shot_chart_store = ShotChartStore()
                        # Build game dict
                        gid = f"{home_team.team_name}_{away_team.team_name}_{self.current_date.isoformat()}"
                        game_dict = {
                            "game_id": gid,
                            "date": self.current_date.isoformat(),
                            "home": home_team.team_name,
                            "away": away_team.team_name,
                            "shots": shotmap,  # list of dicts from _record_shotmap
                        }
                        self.shot_chart_store.add(game_dict)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)  # shot chart export is non-fatal
                # Only allow closing once the final whistle has played
                try:
                    win_ref['win'].protocol("WM_DELETE_WINDOW", win_ref['win'].destroy)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            win_ref['win'] = None

            # Muck 2026-10-02: hide the day-sim loading toast before the
            # visualizer opens -- the visualizer IS the feedback while
            # watching; the loading bar should only show for quick-sim.
            # Never raises; overlay is re-shown by the day loop if needed.
            try:
                self._update_day_sim_overlay(False)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            win = open_pbp_window(self, home_team, away_team, on_complete=_on_done,
                                  rivalries=getattr(getattr(self, "league", None),
                                                    "rivalries", []),
                                  user_team=getattr(self, "user_team", None),
                                  outdoor=outdoor,
                                  coach_instruction=coach_instruction)
            win_ref['win'] = win
            # Prevent closing before the sim finishes: the result is needed below.
            # (Re-enabled by _on_done when game_end plays.)
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            # Failsafe: if the sim thread dies without emitting game_end, don't
            # trap the user forever. Only release the close-block once the sim
            # thread has actually finished — a healthy game runs ~7+ minutes at
            # 1x, so a flat 3-minute timer would let the user close mid-game and
            # we'd process a partial result as final.
            def _failsafe():
                try:
                    if getattr(win, 'sim_done', False):
                        win.protocol("WM_DELETE_WINDOW", win.destroy)
                        return
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    win.after(60000, _failsafe)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            win.after(180000, _failsafe)
            # Absolute backstop: never trap the user longer than 12 minutes.
            try:
                win.after(720000,
                          lambda: win.protocol("WM_DELETE_WINDOW", win.destroy))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            self.wait_window(win)

            sim = holder.get('sim')
            if sim is None:
                # Closed before the final whistle (backstop) or the sim thread
                # died: the visual sim is partial/unusable. Fall back to a fast
                # silent sim so the recorded result is always a valid full game.
                from simulation import GameSim as _GameSim
                sim = _GameSim(home_team, away_team)
                # Perf: silent fallback sim never has visual consumers.
                sim._suppress_skate = True
                sim.simulate_game()

            home_score = getattr(sim, 'home_score', 0)
            away_score = getattr(sim, 'away_score', 0)
            scores = (home_score, away_score)
            if home_score > away_score:
                winner, loser = home_team, away_team
            elif away_score > home_score:
                winner, loser = away_team, home_team
            else:
                # Should not happen (OT/shootout always resolves), pick home
                winner, loser = home_team, away_team

            events = getattr(sim, 'game_log', []) or []
            notable_events = list(getattr(sim, 'notable_events', []) or [])

            # Career service time (waiver-exemption input).
            try:
                self._credit_nhl_games_played(home_team, away_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # GameSim notable events lack period info; derive OT/shootout from the
            # played PBP stream so standings award the OTL point correctly.
            pbp_events = holder.get('pbp_events', [])
            periods = {e.get('period', 0) for e in pbp_events if isinstance(e, dict)}
            went_to_ot = any(p > 3 for p in periods)
            had_shootout = any(isinstance(e, dict) and e.get('type') == 'shootout_end'
                               for e in pbp_events)
            if went_to_ot:
                notable_events.append({'period': 5 if had_shootout else 4,
                                       'event': 'overtime'})

            # Adaptive Rivals: revert AI tactics + file tactical intel
            if _adapted_team is not None:
                try:
                    from adaptive_rivals import revert_adaptation
                    revert_adaptation(_adapted_team, _adapted_plan)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                try:
                    import tactics as _tx
                    _ts = ((getattr(sim, 'team_stats', None) or {})
                           .get(user_name, {})) or {}
                    _ppg = _ts.get('power_play_goals', 0) or 0
                    _ppo = _ts.get('power_play_opportunities', 0) or 0
                    _pp_pct = (_ppg / _ppo) if _ppo else None
                    _ugoals = (home_score if home_team.team_name == user_name
                               else away_score)
                    _agoals = (away_score if home_team.team_name == user_name
                               else home_score)
                    _tx.record_tactical_intel(_adapted_team, user, _ugoals,
                                              _agoals, _ts.get('shots_on_goal'),
                                              _pp_pct)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            return winner, loser, scores, events, notable_events, sim

    def _simulate_games_batch(self, games):
            """Simulate multiple games efficiently using LIGHTWEIGHT batch processing"""
            # Ultra-fast simulation for non-user games
            batch_results = []
            user_team = getattr(self, 'user_team', None)  # Add user_team reference

            for game in games:
                # Extract game data. A malformed entry is a data problem, not a
                # sim problem -- it is skipped loudly below, never silently.
                try:
                    if isinstance(game, dict):
                        game_date = game.get('date')
                        home_team = game.get('home_team')
                        away_team = game.get('away_team')
                    elif isinstance(game, tuple) and len(game) >= 3:
                        game_date, home_team, away_team = game[:3]
                    else:
                        continue
                except Exception:
                    continue
                if home_team is None or away_team is None:
                    # Corrupt schedule entry: no two clubs, nothing to sim. Loud
                    # skip -- the season-slate audit flags the short clubs.
                    print(f"🛟 SLATE-GUARANTEE: corrupt schedule entry on "
                          f"{game_date} -- missing "
                          f"{'home' if home_team is None else 'away'} team; "
                          f"entry skipped")
                    continue
                # Watched games were already simmed through the game viewer:
                # the result is recorded and stats are updated. Skip
                # re-simming to avoid double-counting -- mirrors the
                # user-team branch's `game.get('watched')` skip in
                # _process_todays_games. Tuple entries are immutable and
                # never carry the flag; only dicts can be watched.
                if isinstance(game, dict) and game.get('watched'):
                    continue
                # Preseason exhibitions: quick-simmed with no footprint --
                # no stats, no standings, no career GP, no lore.
                is_preseason = isinstance(game, dict) and bool(game.get('preseason'))

                # Pregame presentation is best-effort: a failure here must never
                # take the game down with it, and never `continue` past the sim.
                _outdoor_info = None
                try:
                    # Narrative ledger: grudge-week presentation for non-user games.
                    # One dict lookup per game; only genuine league-wide feuds
                    # (weight >= 60) earn the inbox card. Never blocks the sim.
                    # (Skipped for preseason -- exhibitions build no lore.)
                    if not is_preseason:
                        try:
                            from narrative_ledger import (get_ledger, interpret,
                                                          incident_short)
                            from headlines import deliver_spec as _deliver_spec
                            _led = get_ledger(self)
                            _cand = _led.callback_candidate(home_team.team_name,
                                                            away_team.team_name)
                            if _cand is not None and _cand.get("weight", 0) >= 60:
                                _facts = _cand.get("facts") or {}
                                _home = home_team.team_name
                                _spec = {
                                    "kind": "grudge_callback",
                                    "home": _home,
                                    "away": away_team.team_name,
                                    "short": incident_short(_facts),
                                    "first_meeting": not _cand.get("ref_count"),
                                    "room_line":
                                        interpret(_cand, "room", _home) or "",
                                    "fans_line":
                                        interpret(_cand, "fans", _home) or "",
                                    "media_line":
                                        interpret(_cand, "media", _home) or "",
                                    "league_line":
                                        interpret(_cand, "league", _home) or "",
                                    "involved": (home_team.team_name,
                                                 away_team.team_name),
                                }
                                if _deliver_spec(self, _spec):
                                    _led.mark_referenced(_cand["id"])
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)

                    # Grudge-week presentation for genuine feuds (sellout talk,
                    # loud-building billing); hollow overhype gets graded post-game.
                    # (Not for preseason.)
                    if not is_preseason:
                        self._grudge_week_market(game_date, home_team, away_team)
                    # Legacy events: outdoor-game billing (~3/season, no spam).
                    _outdoor_info = None
                    try:
                        import outdoor_games as _ogb
                        _outdoor_info = _ogb.outdoor_info_for(game)
                        if _outdoor_info is not None:
                            self._deliver_outdoor_pregame(_outdoor_info, home_team,
                                                         away_team)
                    except Exception:
                        _outdoor_info = None
                    # Pregame ceremony (news only on the lightweight path).
                    try:
                        import immortality as _im4
                        _im4.consume_ceremony(self, home_team, None)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                except Exception as _pre_e:
                    # Pregame presentation failed -- log it loudly, keep the
                    # game. The sim below still runs; nothing is dropped.
                    import traceback as _tb
                    print(f"Pregame presentation failed (non-fatal, game still "
                          f"simmed): {_pre_e}")
                    _tb.print_exc()

                # SLATE GUARANTEE (2026-10-02, BUG-003/004/005): the sim below
                # NEVER raises and NEVER drops the game. Tier 0 is the normal
                # path (full event sim for 'full' leagues, otherwise the
                # lightweight sim); a failure retries via the lightweight sim;
                # a further failure falls back to a deterministic, loudly-logged
                # last-resort result. The preseason flag flows through every
                # tier -- exhibitions never touch standings or stats.
                winner, loser, scores, went_to_ot, full_sim = \
                    self._sim_game_guaranteed(home_team, away_team, game,
                                               game_date, is_preseason)
                _went_so = bool(full_sim is not None and (
                    getattr(full_sim, 'went_to_shootout', False)
                    or getattr(full_sim, '_so_winner', None)))

                # Post-game processing is best-effort too: even if it fails,
                # the result is still recorded below -- the game is never
                # dropped, and the season slate stays whole.
                try:
                    # Career service time: every rostered player on both clubs
                    # banks one NHL game (waiver-exemption input). Not in
                    # preseason.
                    try:
                        self._credit_nhl_games_played(home_team, away_team,
                                                      preseason=is_preseason)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                    # Update standings immediately (no batch delay) -- never for
                    # preseason exhibitions.  Full sims flag shootouts
                    # (SO win = W only, not ROW); the lightweight path
                    # has no shootout, its OT wins book as ROW.
                    _went_so = bool(full_sim is not None and (
                        getattr(full_sim, 'went_to_shootout', False)
                        or getattr(full_sim, '_so_winner', None)))
                    self._update_standings_fast(home_team, away_team, winner, scores, went_to_ot,
                                                preseason=is_preseason,
                                                shootout=_went_so)

                    # Legacy events: permanent season memory for outdoor games.
                    if _outdoor_info is not None:
                        try:
                            import outdoor_games as _ogr
                            _ogr.record_outdoor_result(self, _outdoor_info,
                                                       scores[0], scores[1])
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)

                    # Media engine: post-game coverage (cheap, additive).
                    try:
                        import media_engine
                        _mev = media_engine.cover_game(
                            getattr(self, 'league', None), home_team, away_team,
                            winner, loser, scores, went_to_ot, game_date,
                            # R13: _record_game_result runs below, so tonight
                            # is not in team.recent_results yet.
                            tonight_recorded=False)
                        media_engine.route_events(self, _mev, game_date)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                    # Tactics: rooms learn their systems one game at a time.
                    try:
                        import tactics as _tx
                        _tx.tick_tactics_familiarity(home_team)
                        _tx.tick_tactics_familiarity(away_team)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                except Exception as _post_e:
                    # Post-game processing failed -- log it loudly (BUG-001
                    # diagnostic: full traceback, never just str(e)) but keep
                    # the result anyway. The game is NEVER dropped.
                    import traceback as _tb2
                    print(f"Post-game processing failed (non-fatal, result "
                          f"kept): {_post_e}")
                    _tb2.print_exc()

                # GUARANTEED: a scheduled game always produces a recorded
                # result -- this line is reached for every non-corrupt entry,
                # no matter which sim tier produced the result or whether the
                # presentation/processing above failed.
                batch_results.append((game_date, home_team, away_team, winner,
                                      loser, scores, went_to_ot, full_sim,
                                      is_preseason, _went_so))

            # Store minimal game results for performance
            for game_date, home_team, away_team, winner, loser, scores, went_to_ot, full_sim, is_preseason, went_so in batch_results:
                home_score, away_score = scores
                # Club finances (Item 4): AI clubs earn their gate too.
                try:
                    import club_finances as _cf_batch
                    _cf_batch.record_home_gate(
                        home_team, away_team, game_date,
                        preseason=bool(is_preseason))
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

                # Lore: deliver any headlines the sim collected (line brawls,
                # ...), including CPU-vs-CPU games.
                if full_sim is not None:
                    try:
                        import headlines
                        headlines.drain_sim_headlines(self, full_sim)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                # Narrative: quick-simmed games never modeled fights/brawls, so
                # roll them post-game through the shared incident module; record
                # the night's stories for both engines. Headlines only if the
                # user's team was involved (no league-wide spam).
                # (Skipped for preseason -- exhibitions build no lore.)
                _gfights = 0
                if not is_preseason:
                    try:
                        _sim_cls = type(full_sim).__name__ if full_sim is not None else ""
                        _nres = self._narrative_postgame(
                            full_sim, home_team, away_team, scores,
                            went_ot=bool(went_to_ot),
                            shootout=bool(went_so),
                            roll_incidents=_sim_cls != "GameSim",
                            deliver_headlines=bool(user_team) and
                            user_team in (home_team, away_team),
                            game_date=game_date)
                        _gfights = int((_nres or {}).get("fights", 0) or 0)
                    except Exception:
                        _gfights = 0

                # W3: post-game wear-and-tear -> persistent player condition.
                # GameSim path only (it records real per-player TOI seconds; the
                # lightweight path tracks no TOI). Rest days come from the actual
                # schedule date gaps (back-to-backs included).
                if full_sim is not None and not is_preseason:
                    try:
                        from condition_system import apply_postgame_wear_for_game
                        _toi = dict(getattr(full_sim, 'player_toi_seconds', None) or {})
                        _gsec = float(getattr(full_sim, '_w3_game_seconds', 0.0) or 0.0)
                        _gf = getattr(full_sim, 'goaltender_fatigue', None) or {}
                        try:
                            from game_classes import PlayerPosition as _W3_PP
                            for _team in (home_team, away_team):
                                for _p in getattr(_team, 'roster', []) or []:
                                    if getattr(_p, 'primary_position', None) == _W3_PP.GOALIE \
                                            and _gf.get(getattr(_p, 'id', None), 100) < 100:
                                        _toi[_p.id] = _gsec  # dressed goalie: whole game
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        _intensity = max(0.8, min(1.4, float(
                            getattr(full_sim, 'physical_intensity', 1.0) or 1.0)))
                        if went_to_ot:
                            _intensity = min(1.5, _intensity + 0.1)
                        apply_postgame_wear_for_game(
                            home_team, away_team, game_date,
                            getattr(self.league, 'schedule', None),
                            toi_by_id=_toi, intensity=_intensity)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                # Store minimal game result
                game_result = {
                    'date': game_date,
                    'home_team': home_team,
                    'away_team': away_team,
                    'home_score': home_score,
                    'away_score': away_score,
                    'winner': winner,
                    'events': [],  # No events for batch games
                    'notable_events': [],  # No notable events
                    'player_ratings': {},  # No player ratings
                    # Bulk event log (canonical conversion of the real
                    # generated events; was [] -> empty Replay).
                    'event_log': (getattr(
                        self, '_bulk_event_log_by_game', {}) or {}).pop(
                        (home_team.team_name, away_team.team_name), []),
                    'game_stats': (getattr(
                        self, '_bulk_game_stats_by_game', {}) or {}).pop(
                        (home_team.team_name, away_team.team_name), {}),
                    'overtime': went_to_ot,  # Track OT for OTL points
                    # Per-game SO flag carried in batch_results: the old
                    # reading the loop local read the LAST first-loop
                    # game's flag for every recorded result.
                    'shootout': bool(went_so),
                    'preseason': bool(is_preseason),
                    # Lightweight per-game team_stats (PP/PK/saves):
                    # stashed by _lightweight_team_stats, previously
                    # never attached, so standings PP/PK/SV derivation
                    # saw only full-sim games.
                    'team_stats': (getattr(
                        self, '_lightweight_stats_by_game', {}) or {}).pop(
                        (home_team.team_name, away_team.team_name), {}),
                    # Post-game Lines tab: the combos actually dressed
                    # (Muck 2026-10-02). Never raises; empty when unknown.
                    'lines': self._snapshot_game_lines(home_team, away_team),
                    'generator': 'bulk',
                    'matchup_rows': (getattr(
                        self, '_bulk_matchups_by_game', {}) or {}).pop(
                        (home_team.team_name, away_team.team_name), []),
                    'commentary': (getattr(
                        self, '_bulk_commentary_by_game', {}) or {}).pop(
                        (home_team.team_name, away_team.team_name), {}),
                }
                if full_sim is not None:
                    # Full-detail league: keep the event stream for reports/viewer
                    game_result['event_log'] = getattr(full_sim, 'event_log', []) or []
                    game_result['notable_events'] = getattr(full_sim, 'notable_events', []) or []
                    game_result['events'] = getattr(full_sim, 'game_log', []) or []
                    game_result['game_stats'] = getattr(full_sim, 'game_stats', {}) or {}
                    game_result['team_stats'] = getattr(full_sim, 'team_stats', {}) or {}
                    game_result['generator'] = {
                        "SpatialHockeySim": "spatial",
                        "GameSim": "full",
                        "AdvancedGameSim": "quick"}.get(
                            type(full_sim).__name__,
                            type(full_sim).__name__)
                    game_result['matchup_rows'] = _matchup_rows_of(full_sim)
                    # Spatial/full team_stats may lack entries/xG keys;
                    # the report extractor reads them off the sim.
                    try:
                        import tactical_report as _tr_full
                        game_result['tactical_report'] = \
                            _tr_full.report_from_sim(
                                full_sim, home_team, away_team,
                                focus_name=getattr(
                                    getattr(self, 'user_team', None),
                                    'team_name', None),
                                date=game_date)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # NEW-A6: same TOI/fatigue snapshot as the detailed path.
                    try:
                        _toi, _fat = self._snapshot_game_toi_fatigue(
                            full_sim, home_team, away_team)
                        game_result['player_toi'] = _toi
                        game_result['player_fatigue'] = _fat
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)

                # Add to game results (keeps the date/matchup indexes in sync)
                self._record_game_result(game_result)

                # Three stars of the game (regular season only).
                try:
                    import stars as _stars_mod2
                    _stars_mod2.record_game_stars(
                        game_result, home_team, away_team,
                        preseason=is_preseason, game_date=game_date)
                except Exception as _se2:
                    print(f"Three-stars error (non-fatal): {_se2}")

                # Hollow overhype: marketed as grudge week, delivered a
                # snoozer -- the marketing wrote checks the game couldn't cash.
                # (_gfights came from the narrative post-game hook above, which
                # also stamped _fights_total onto the sim.)
                self._grudge_week_grade(game_date, home_team, away_team,
                                        home_score, away_score, went_to_ot,
                                        fights=_gfights)

                # Only generate news for user team games
                if user_team and user_team in (home_team, away_team):
                    opponent = away_team if user_team == home_team else home_team
                    result = "won" if (winner == user_team) else "lost"
                    # Format score from user team perspective
                    if user_team == home_team:
                        user_score = home_score
                        opp_score = away_score
                    else:
                        user_score = away_score
                        opp_score = home_score

                    self.add_news(f"Your team {result} {user_score}-{opp_score} against {opponent.team_name}.")

            # Clean up game tracking flags
            all_teams = []
            for game in games:
                try:
                    # Extract teams based on game format (same logic as above)
                    if isinstance(game, dict):
                        home_team = game.get('home_team')
                        away_team = game.get('away_team')
                    elif isinstance(game, tuple) and len(game) >= 3:
                        _, home_team, away_team = game[:3]
                    else:
                        continue

                    if home_team:
                        all_teams.append(home_team)
                    if away_team:
                        all_teams.append(away_team)
                except Exception:
                    continue

            for team in all_teams:
                if hasattr(team, 'roster'):
                    for player in team.roster:
                        if hasattr(player, '_game_added'):
                            delattr(player, '_game_added')

    def _start_offseason(self):
            """Start the offseason phase."""
            # Season continuity guard (Muck 2026-10-02): validate that the
            # season year follows recorded history without gaps before any
            # rollover logic runs. Detection only -- never blocks or mutates.
            try:
                self._validate_season_continuity()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Cup recap backstop: if the champion was decided outside the daily
            # loop (bulk sims), the inbox still gets the awarding story. Once.
            try:
                self._maybe_send_cup_recap()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Controversy cooldown + staff rep + Cup bonus. Reads standings before
            # league.end_of_season() wipes them.
            self._update_offseason_reputations()
            # Season goals payoff (season_goals.py): players who hit their
            # targets earn attribute/potential/morale boosts; misses cost
            # a little morale. Must run before league.end_of_season() wipes
            # the stats it reads. Ported from mainline (was defined but
            # never called there either -- now actually wired).
            try:
                import season_goals as _sg
                _all_players = []
                for _t in (getattr(getattr(self, "league", None), "teams", None) or []):
                    _all_players.extend(getattr(_t, "roster", None) or [])
                    _all_players.extend(getattr(_t, "ahl_roster", None) or [])
                _goal_report = _sg.evaluate_season_goals(_all_players)
                _hits = sum(1 for _r in _goal_report if _r.get("hit"))
                if _goal_report:
                    self.add_news(
                        f"Season goals settled: {_hits}/{len(_goal_report)} "
                        f"targets hit.")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Captaincy torch-passing (captaincy_change.py): AI clubs rarely
            # and conservatively hand the C to a plainly worthier successor.
            # Same assess/apply logic the human GM faces -- no free lunch.
            try:
                self._ai_offseason_captaincy_changes()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # League Memory: record the completed season (champion, awards,
            # standings) before league.end_of_season() wipes the stats.
            # A failed archive must be LOUD, not silent: without it the
            # season-end recap reads post-wipe zeros (BOT-005).
            try:
                self._record_season_to_history()
            except Exception:
                debug_print("SEASON ARCHIVE FAILED (non-fatal):")
                import traceback
                traceback.print_exc()
            # Board season review (manager_career.BoardSystem.season_review):
            # the year-end reckoning -- expectation vs reality, confidence
            # delta, and the season rollover (honeymoon decay, patience
            # erosion, counter resets). Must run before league.end_of_season()
            # wipes the standings and stats it reads. Previously this method
            # had no caller, so every season played as "year 1" forever.
            try:
                self._offseason_board_review()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Immortality (immortality.py): retirements, HOF ballot, retired
            # numbers, era arguments. Runs on recorded career totals, before
            # league.end_of_season() wipes the stats. Purely additive.
            try:
                self._offseason_immortality()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Copycat league: AI teams steal the Cup champion's systems.
            # (Familiarity cost included -- copying isn't free.)
            try:
                import tactics as _tx
                _CAT_LABEL = {"pp": "power play", "pk": "penalty kill",
                              "ozone": "offensive-zone system",
                              "forecheck": "forecheck",
                              "dzone": "defensive-zone coverage"}
                for _tn, _cat, _sys, _lore in _tx.offseason_copycat(
                        getattr(self, 'league', None)):
                    _sysname = _tx.CATALOGS.get(_cat, {}).get(_sys, {}).get(
                        "name", _sys)
                    _lorebit = f" — {_lore}" if _lore else ""
                    self.add_news(
                        f"Copycat league: {_tn} install the {_sysname} "
                        f"{_CAT_LABEL.get(_cat, 'system')} after watching the "
                        f"champions win with it{_lorebit}.")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Buyout window (June 15-30, real NHL timing): AI GMs clear dead
            # weight; the user's candidates arrive as an interactive inbox
            # message (same pattern as RFA qualifying). The stamped date moves
            # INTO the window -- previously the July-1 jump skipped June 15-30
            # entirely, so the transaction_windows gate meant nobody (user or
            # AI) could ever execute a buyout. Runs before the draft (June
            # 23-25), matching the real calendar order.
            try:
                self._set_current_date(date(self.league.season_year + 1, 6, 15))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                import buyout_window as _bw
                _bw_summary = _bw.process_buyout_window(
                    self.league, app=self, rng=getattr(self, "_rng", None)) or {}
                _n_bought = len(_bw_summary.get("ai_buyouts") or [])
                if _n_bought:
                    self.add_news(
                        f"Buyout window (June 15-30): {_n_bought} player"
                        f"{'s' if _n_bought != 1 else ''} bought out "
                        f"league-wide.")
            except Exception:
                debug_print("Buyout window failed (non-fatal):")
                import traceback
                traceback.print_exc()
            # Tentpole guarantee: the draft lottery (May 8) and entry draft
            # (June 23-25) are date-triggered, but the July-1 jump below would
            # otherwise skip them every season. Run them now when missed; the
            # per-year guards make it a no-op when the date path already ran.
            # Must precede league.end_of_season(), which wipes the standings the
            # draft order is built from.
            self._guarantee_offseason_tentpoles()
            # D5: offseason staff carousel -- AI clubs approach expiring
            # staff (the "stud assistant in his final year who wants a
            # head-coach job" case). Runs BEFORE end_of_season() so the
            # tick below only decrements the staff who stayed.
            try:
                import staff_poaching as _sp
                _pn5 = _sp.offseason_staff_poach(self.league, self.user_team)
                if _pn5:
                    self.league.staff_contract_news = (
                        list(getattr(self.league, "staff_contract_news", None)
                             or []) + [str(_m) for _m in _pn5])
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Age players and reset stats
            self.league.end_of_season()

            # D5 follow-up: the contract tick above held expired staff for
            # renewal instead of releasing them. Their offer arrives as one
            # interactive inbox message (never a popout). Decline/ignore
            # walks them to the free-agent pool.
            # MP: every human-managed club gets its own message; clients
            # answer via the routed staff_renew action.
            try:
                import staff_renewals as _srq
                _human = []
                try:
                    from game_classes import is_human_managed as _ihm
                    for _t in (getattr(self.league, "teams", None) or []):
                        try:
                            if _ihm(_t):
                                _human.append(_t)
                        except Exception:
                            continue
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                if not _human:
                    _uq = getattr(self, "user_team", None)
                    if _uq is not None:
                        _human = [_uq]
                for _hq in _human:
                    _srq.queue_user_renewal_message(self.league, _hq, self)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Draft rights lifecycle: end_of_season() (game_classes) collected
            # re-entry / UFA / retirement / warning messages on league.rights_news.
            # Flush them to the inbox here (the monthly Jan-Jun beat hook would
            # otherwise hold July's rights news until January).
            try:
                _rn = list(getattr(self.league, "rights_news", None) or [])
                for _msg in _rn:
                    try:
                        self.add_news(str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _rn:
                    self.league.rights_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Prospect junior/college award headlines from end_of_season.
            try:
                _pn = list(getattr(self.league, "prospect_awards_news", None)
                           or [])
                for _msg in _pn:
                    try:
                        self.add_news("🏆 " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _pn:
                    self.league.prospect_awards_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Rivalry-review verdicts from end_of_season.
            try:
                _rn = list(getattr(self.league, "rivalry_review_news", None)
                           or [])
                for _msg in _rn:
                    try:
                        self.add_news("⚔️ " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _rn:
                    self.league.rivalry_review_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # D5: staff contract expiries + offseason poach moves.
            try:
                _sn = list(getattr(self.league, "staff_contract_news", None)
                           or [])
                for _msg in _sn:
                    try:
                        self.add_news("🧑‍💼 " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _sn:
                    self.league.staff_contract_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Item 9: veterans who retired into the staff market.
            try:
                _vn = list(getattr(self.league, "staff_market_news",
                                   None) or [])
                for _msg in _vn:
                    try:
                        self.add_news("🧑‍💼 " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _vn:
                    self.league.staff_market_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Snapshot staff breakthrough headlines for the year-end recap
            # (delivered below), which runs after these lists are drained.
            try:
                self._season_review_staff_news = list(
                    getattr(self.league, "staff_breakthrough_news", None) or [])
            except Exception:
                self._season_review_staff_news = []
            # Staff breakthrough headlines from end_of_season.
            try:
                _bn = list(getattr(self.league, "staff_breakthrough_news", None)
                           or [])
                for _msg in _bn:
                    try:
                        self.add_news("📈 " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _bn:
                    self.league.staff_breakthrough_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # ELC slide headlines from end_of_season (CBA 9.1(d)).
            try:
                _sn = list(getattr(self.league, "elc_slide_news", None) or [])
                for _msg in _sn:
                    try:
                        self.add_news("📝 " + str(_msg))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _sn:
                    self.league.elc_slide_news = []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Restricted free agency (rfa_system.py): qualifying offers at the
            # real CBA minimums, rare AI offer sheets with real pick
            # compensation, and salary arbitration at real-life-calibrated filing
            # rates. AI clubs are processed end-to-end; the user's qualifying
            # decisions arrive as an interactive inbox message. Runs after
            # end_of_season() expired the contracts above.
            try:
                import player_decision as _pd
                _pd.seed_league_decision_fields(self.league)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                import rfa_system as _rfa
                _rfa_summary = _rfa.process_rfa_offseason(
                    self.league, app=self, rng=getattr(self, "_rng", None))
                if _rfa_summary.get("arbitration_awards"):
                    self.add_news(
                        f"Arbitration tracker: "
                        f"{_rfa_summary['arbitration_filings']} filed, "
                        f"{len(_rfa_summary['arbitration_awards'])} resolved.")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # BUG-015: generate the new season's slate. generate_schedule() was
            # only ever called on new-career paths, so after the first rollover
            # the league had zero scheduled games -- season 2+ never started
            # (standings frozen at 0-0-0, the season-end safety net had no last
            # date to key on). Real NHL timing: the schedule drops in late June,
            # i.e. right here, before the July-1 jump. The template cache makes
            # the rebuild cheap; generation is deterministic per season_year so
            # a re-run is idempotent.
            try:
                self.league.generate_schedule()
                try:
                    import outdoor_games as _og
                    _og.schedule_outdoor_games(self.league)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            except Exception:
                import traceback
                traceback.print_exc()
            # A new schedule was generated: drop cached season dates/games so the
            # season-end safety net in simulate_day recomputes from the new slate
            # instead of the previous season's.
            self._season_last_game_date = None
            if hasattr(self, '_schedule_cache'):
                self._schedule_cache.clear()
            if hasattr(self, '_strength_cache'):
                self._strength_cache.clear()

            # Generate new draft class (quality from settings: Weak/Normal/Strong/Generational)
            # The upcoming entry draft is held in June of next calendar year; stamp
            # the class with that year and fold in this summer's rights re-entries
            # (unsigned CHL prospects re-entering the draft). The class is
            # regenerated for real on draft day in _hold_entry_draft, which clears
            # league.draft_reentries after consuming them -- so this call must NOT
            # clear the list.
            draft_quality = self.get_settings().get('simulation', {}).get('draft_class_quality', 'Normal')
            from draft_generator import generate_draft_class
            _gen_kwargs = {"num_prospects": 336, "quality": draft_quality}  # 7 rounds x 32 = 224 picks + ~112 undrafted (Eastside-style)
            try:
                import inspect as _inspect
                _params = _inspect.signature(generate_draft_class).parameters
                if "draft_year" in _params:
                    _gen_kwargs["draft_year"] = self.league.season_year + 1
                if "reentries" in _params:
                    _gen_kwargs["reentries"] = getattr(self.league, "draft_reentries", None) or []
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self.league.draft_prospects = generate_draft_class(**_gen_kwargs)  # 336 = 224 picks + ~112 undrafted
            # Stamp the class year (comment above promised it; code
            # didn't): prune_long_run/invariant stale-pool checks key
            # on draft_prospects_year, so a lagging stamp could clear
            # or flag this fresh class at rollover.
            self.league.draft_prospects_year = self.league.season_year + 1

            # Undrafted European free agents: a thin yearly batch (4-8, ~5) of
            # older Euro-league players appended to the FA pool. Mostly AHL/tweener
            # material with usually 0-1 plausible NHL gamble; true impact talent at
            # ~10%/offseason, never scheduled. The AI sees them as ordinary free
            # agents. Runs once per real offseason, before the July-1 jump
            # (guarded by league._euro_fa_year -- a second pass for the same
            # offseason would append a duplicate batch).
            try:
                from euro_free_agents import run_euro_free_agency
                _efa_year = self.league.season_year
                if getattr(self.league, "_euro_fa_year", None) != _efa_year:
                    _efa_summary = run_euro_free_agency(
                        self.league, _efa_year, app=self) or {}
                    if _efa_summary.get("added"):
                        self.league._euro_fa_year = _efa_year
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Post-draft "steal of the draft" retrospective: late-round picks whose
            # displayed stock has exploded since draft day get their retrospective
            # now, once per player, rather than pre-draft hype they never had.
            try:
                from draft_stories import steal_retrospective
                for _story in (steal_retrospective(self.league) or [])[:2]:
                    self.add_news(
                        f"{_story.get('title', 'Draft')} — {_story.get('text', '')}")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Reset the deadline manager's per-season state so last year's
            # trade activity doesn't leak into the new season's intel panel.
            try:
                from trade_deadline_manager import get_deadline_manager
                get_deadline_manager(getattr(self, 'game_manager', None)).reset_for_new_season()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Rollover line rebuild + AI roster fill (year playtest
            # 2027-07-01: 156 stale lineup slots, 109 unavailable, 19
            # dress-short, 14 under floor). This flow jumps straight
            # to Jul 1 and returns, so the day's daily_compliance
            # never runs. AI clubs are made dressable NOW from
            # within (recalls/waivers/loans/fillers) and every
            # club's lines rebuilt -- but NO market signings inside
            # the rollover: emergency/floor/depth instant signings
            # here drained the FA pool before the human GM's Jul 1
            # (149 pre-existing FAs signed, best remaining 81).
            # Floor/depth signings heal on the Jul 2 daily tick,
            # with the human in the market; human clubs get lines
            # only (signings stay their call).
            try:
                _nhl_roll = [t for t in (getattr(self.league, "teams", None)
                                         or [])
                             if getattr(t, "league_name",
                                        "National Hockey League")
                             == "National Hockey League"]
                _roll = self.ai_manager.rollover_roster_fill(
                    _nhl_roll,
                    getattr(self.league, "free_agents", []),
                    date(self.league.season_year, 7, 1),
                    league=self.league, app=self)
                if _roll.get("floor_deferred"):
                    self.add_news(
                        "July 1: free agency opens with "
                        f"{len(_roll['floor_deferred'])} AI club(s) "
                        "under the salary floor -- they will sign "
                        "back up as the market moves; lines rebuilt "
                        "league-wide.")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Update the current date to offseason
            self._set_current_date(date(self.league.season_year, 7, 1))  # Jump to July 1st (Free Agency)

            self._ui_notify("info",
                            f"Welcome to the {self.league.season_year}-{self.league.season_year + 1} offseason!\n\n"
                            "• Players have aged one year\n"
                            "• Stats have been reset\n"
                            "• New draft class available\n"
                            "• Free agency is now open")

            self.update_all_views()

    def _update_day_sim_overlay(self, busy, status=""):
            """Show/hide the day-sim loading toast (Muck 2026-10-02).

            The day sim blocks the main thread; without a visible loading
            prompt the app looks crashed. The toast is a small non-modal
            spinner + status in the bottom-right corner -- deliberately not
            modal and not centered, so it never covers crucial info and can
            never block the Game Day Watch/Quick choice. Never raises.
            """
            try:
                overlay = getattr(self, '_day_sim_overlay', None)
                if busy:
                    if overlay is None or not overlay.is_showing:
                        try:
                            DaySimLoadingOverlay = importlib.import_module("day_sim_loading").DaySimLoadingOverlay
                            overlay = DaySimLoadingOverlay(self)
                            self._day_sim_overlay = overlay
                        except Exception:
                            return
                    if status:
                        try:
                            overlay.set_status(status)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                else:
                    # Auto-advance owns the overlay between days: keep it up
                    # (no flicker) and show the new date instead of tearing it
                    # down and rebuilding it every day.
                    if getattr(self, '_auto_advance', False):
                        if overlay is not None and bool(overlay.is_showing):
                            try:
                                overlay.set_status(
                                    "Auto-advancing… %s  (ESC to stop)"
                                    % self.current_date.strftime('%b %d, %Y'))
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                        return
                    if overlay is not None:
                        try:
                            overlay.destroy()
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        try:
                            self._day_sim_overlay = None
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _update_team_colors(self):
            """Update button colors to match the user's team colors"""
            if hasattr(self, 'user_team') and self.user_team and hasattr(self, 'modern_theme'):
                self.modern_theme.update_team_colors(self.style, self.user_team.team_name)
            # App-wide accent follows the user's team: every CustomTkinter
            # widget built after this call (nav pills, primary buttons,
            # selected states) and the game visualizer wear the team color.
            try:
                if getattr(self, 'user_team', None):
                    ctk_theme = importlib.import_module("ctk_theme")
                    from team_identity_system import accent_for_team
                    accent, hover, _text = accent_for_team(self.user_team.team_name)
                    ctk_theme.set_team_accent(accent, hover, _text)
                    # Plain-tkinter dashboard reads modern_ui.AppColors at
                    # build time -- keep it in step (ACCENT_BG is a whisper
                    # of the accent over the window background).
                    AppColors = importlib.import_module("modern_ui").AppColors
                    AppColors.ACCENT = accent
                    AppColors.ACCENT_DIM = hover
                    AppColors.ACCENT_BG = _mix_hex(accent, "#0e0e11", 0.85)
                    # Contrast-safe text colors for the team accent: _text is
                    # readable ON the accent (standings, buttons); the on-dark
                    # variant is the accent itself made readable on dark bgs.
                    AppColors.ACCENT_TEXT = _text
                    from team_identity_system import ensure_text_contrast
                    # The on-dark variant is ensured against the actual whisper
                    # bg it sits on (PillBadge), not pure dark -- the whisper is
                    # a touch lighter and that matters at the margin.
                    AppColors.ACCENT_ON_DARK = ensure_text_contrast(
                        accent, AppColors.ACCENT_BG)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    # --- Critical sim methods from HockeyManagerGUI ---

    def _record_game_result(self, game_result):
        """Append a game result and keep the derived indexes in sync."""
        # Item 6: stamp the tactical why-report (focus = user club
        # when involved) so Tactics > Post-Game Why reads real data
        # for every generator. Never blocks recording.
        try:
            import tactical_report as _tr_rec
            _focus = getattr(getattr(self, "user_team", None),
                             "team_name", None)
            _names = {getattr(game_result.get(k), "team_name", None)
                      for k in ("home_team", "away_team")}
            _tr_rec.attach_to_result(
                game_result,
                focus_name=_focus if _focus in _names else None)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self.game_results.append(game_result)
        # Stamp the schedule entry itself (played/score/OT/SO/preseason):
        # entries were never stamped, so once game_results trimmed (or
        # after a save/MP sync dropped scores) played exhibitions and
        # regular games reopened as unplayed on the Schedule screen.
        try:
            _rk = self._result_date_key(game_result.get("date"))
            _hn = getattr(game_result.get("home_team"), "team_name", None)
            _an = getattr(game_result.get("away_team"), "team_name", None)
            _sched = getattr(getattr(self, "league", None),
                             "schedule", None) or []
            for _e in _sched:
                if not isinstance(_e, dict) or _e.get("played"):
                    continue
                if self._result_date_key(_e.get("date")) != _rk:
                    continue
                if (getattr(_e.get("home_team"), "team_name", None) == _hn
                        and getattr(_e.get("away_team"),
                                    "team_name", None) == _an):
                    _e["played"] = True
                    _e["home_score"] = int(
                        game_result.get("home_score", 0) or 0)
                    _e["away_score"] = int(
                        game_result.get("away_score", 0) or 0)
                    _e["overtime"] = bool(game_result.get("overtime"))
                    _e["shootout"] = bool(game_result.get("shootout"))
                    if game_result.get("preseason"):
                        _e["preseason"] = True
                    break
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # League-memory recording (lane4): every recorded game (user
        # + batch) feeds blowout memory, and a win by a club holding
        # an active revenge flag vs the loser settles that flag --
        # record_blowout/has_revenge/clear_revenge previously had
        # zero production callers, so routs were forgotten and
        # revenge never read as taken. Deduped per date/matchup/
        # score so a re-processed result cannot double-record.
        # Preseason builds no lore.
        try:
            if not game_result.get("preseason"):
                _mh = game_result.get("home_team")
                _ma = game_result.get("away_team")
                _mhs = int(game_result.get("home_score", 0) or 0)
                _mas = int(game_result.get("away_score", 0) or 0)
                _mw = game_result.get("winner")
                _mkey = (str(game_result.get("date") or ""),
                         getattr(_mh, "team_name", str(_mh)),
                         getattr(_ma, "team_name", str(_ma)),
                         _mhs, _mas)
                _mseen = getattr(self, "_memory_result_seen", None)
                if _mseen is None:
                    _mseen = self._memory_result_seen = set()
                if _mh is not None and _ma is not None \
                        and _mkey not in _mseen:
                    _mseen.add(_mkey)
                    if len(_mseen) > 4096:
                        _mseen.clear()
                        _mseen.add(_mkey)
                    import revolutionary_systems as _rev_gr
                    _mlg = getattr(self, "league", None)
                    _msy = getattr(_mlg, "season_year", None)
                    _mloser = _ma if _mw is _mh else _mh
                    if _mw is not None and abs(_mhs - _mas) >= 4:
                        _rev_gr.record_blowout_memory(
                            _mlg, _mw, _mloser, season=_msy,
                            date=game_result.get("date"),
                            goals_for=max(_mhs, _mas),
                            goals_against=min(_mhs, _mas))
                    if _mw is not None and _rev_gr.settle_revenge_if_won(
                            _mlg, _mw, _mloser, season=_msy):
                        _ut = getattr(self, "user_team", None)
                        if _ut is not None and getattr(
                                _mw, "team_name", None) == getattr(
                                _ut, "team_name", None):
                            self.add_news(
                                "Revenge taken: "
                                f"{getattr(_mw, 'team_name', 'Your club')} "
                                f"beat {getattr(_mloser, 'team_name', 'them')} "
                                f"{max(_mhs, _mas)}-{min(_mhs, _mas)} -- "
                                "the elimination that set this up is "
                                "answered.")
        except Exception as _mem_gr_e:
            print(f"League-memory result recording failed "
                  f"(non-fatal): {_mem_gr_e}")
        # Spectator publish (MP): one signed PBP batch per recorded
        # game. Guarded -- no host (single-player) is a no-op and a
        # publish failure must never break recording/advance.
        try:
            _host = getattr(self, "mp_host", None)
            _pub = getattr(_host, "broadcast_spectator_events", None)
            if callable(_pub):
                _home = game_result.get("home_team")
                _away = game_result.get("away_team")
                _hn = getattr(_home, "team_name", None) or str(_home or "?")
                _an = getattr(_away, "team_name", None) or str(_away or "?")
                _evs = (game_result.get("events")
                        or game_result.get("pbp_events")
                        or game_result.get("notable_events")
                        or game_result.get("event_log") or [])
                _pub(f"{_an}@{_hn}", list(_evs), meta={
                    "home": _hn, "away": _an,
                    "home_score": game_result.get("home_score"),
                    "away_score": game_result.get("away_score"),
                    "date": str(game_result.get("date") or
                                getattr(self, "current_date", "")),
                    "overtime": bool(game_result.get("overtime")),
                    "shootout": bool(game_result.get("shootout")),
                    "preseason": bool(game_result.get("preseason")),
                    "winner": getattr(game_result.get("winner"),
                                      "team_name", None),
                })
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if self._results_index_src is self.game_results:
            key = self._result_date_key(game_result.get('date'))
            if key is not None:
                self._results_by_date.setdefault(key, []).append(game_result)
                self._results_by_matchup[
                    (key, id(game_result.get('home_team')),
                     id(game_result.get('away_team')))] = game_result
        # Feed team.recent_results (read by hub, arena atmosphere, fan
        # sentiment). Bounded at 30 entries, oldest dropped.
        try:
            home = game_result.get('home_team')
            away = game_result.get('away_team')
            winner = game_result.get('winner')
            wname = getattr(winner, 'team_name', None)
            went_ot = bool(game_result.get('overtime') or game_result.get('shootout'))
            for t in (home, away):
                if t is None:
                    continue
                rr = getattr(t, 'recent_results', None)
                if not isinstance(rr, list):
                    rr = []
                    try:
                        t.recent_results = rr
                    except Exception:
                        continue
                tname = getattr(t, 'team_name', None)
                if wname is not None and tname == wname:
                    rr.append('W')
                elif went_ot:
                    rr.append('OTL')
                else:
                    rr.append('L')
                del rr[:-30]
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Season PP/PK aggregates on Team (advanced_metrics.team_advanced
        # and team_analytics read team.power_play_*; engines only wrote
        # per-game team_stats, so PP%/PK% read permanent 0 there).
        # Preseason exhibitions don't count.
        try:
            if not game_result.get('preseason'):
                _ts_all = game_result.get('team_stats') or {}
                for _t in (game_result.get('home_team'),
                           game_result.get('away_team')):
                    if _t is None:
                        continue
                    _ts = _ts_all.get(getattr(_t, 'team_name', '')) or {}
                    for _k in ('power_play_goals',
                               'power_play_opportunities',
                               'penalty_kill_opportunities',
                               'penalty_kill_goals_against'):
                        setattr(_t, _k, int(getattr(_t, _k, 0) or 0)
                                + int(_ts.get(_k, 0) or 0))
        except Exception as _ppe:
            print(f"team PP/PK aggregate failed: {_ppe}")

    def _sim_game_guaranteed(self, home_team, away_team, game, game_date,
                             is_preseason=False):
        """Simulate one scheduled game; NEVER raises, NEVER drops the game.

        Tiers:
          0 -- normal path: the full event sim for 'full'-detail leagues
               (regular season only), else the lightweight sim.
          1 -- retry via the lightweight sim (skipped when tier 0 already
               was the lightweight path).
          2 -- deterministic last-resort result from roster strength
               (seeded, reproducible, loudly logged).

        The preseason flag flows through every tier: exhibitions never
        touch standings or season stats, in ANY tier. Returns
        (winner, loser, scores, went_to_ot, full_sim) with full_sim None
        unless tier 0 ran the full event sim.
        """
        league_key = game.get('league') if isinstance(game, dict) else None
        _want_full = False
        try:
            _want_full = (self._league_sim_detail(league_key) == 'full'
                          and not is_preseason)
        except Exception as _ld_e:
            # Detail lookup failed: fall through to the lightweight sim.
            self._log_slate_fallback(home_team, away_team, game_date,
                                     _ld_e, tier="full->lightweight",
                                     detail="sim-detail lookup failed")
        if _want_full:
            try:
                winner, loser, scores, went_to_ot, full_sim = \
                    self._simulate_game_full_batch(home_team, away_team)
                return winner, loser, scores, went_to_ot, full_sim
            except Exception as _full_e:
                self._log_slate_fallback(
                    home_team, away_team, game_date, _full_e,
                    tier="full->lightweight",
                    detail="full-batch sim failed; retrying lightweight")
                # Fall through to the lightweight retry below.
        try:
            winner, loser, scores, went_to_ot = \
                self._simulate_game_lightweight(home_team, away_team,
                                                preseason=is_preseason)
            return winner, loser, scores, went_to_ot, None
        except Exception as _light_e:
            self._log_slate_fallback(
                home_team, away_team, game_date, _light_e,
                tier="lightweight->deterministic",
                detail=("lightweight sim failed"
                        + (" after full-batch failure" if _want_full else "")))
        # Tier 2: deterministic last resort. Built to not raise; the
        # belt-and-braces except below is for pathological team objects.
        try:
            return self._slate_deterministic_result(home_team, away_team,
                                                    game_date)
        except Exception as _det_e:
            self._log_slate_fallback(home_team, away_team, game_date,
                                     _det_e, tier="deterministic->coinflip",
                                     detail="deterministic builder failed; "
                                            "absolute last resort")
            import random as _r
            _rng = _r.Random(f"coinflip|{game_date}|"
                             f"{getattr(home_team, 'team_name', '?')}|"
                             f"{getattr(away_team, 'team_name', '?')}")
            if _rng.random() < 0.5:
                return home_team, away_team, (2, 1), False, None
            return away_team, home_team, (1, 2), False, None

    def _standings_row(self, team_name):
        """Standings row with RW/ROW keys.  Rows written before
        RW/ROW were tracked backfill once from retained
        game_results OT/SO flags (capped at booked W; exact only
        over retained results -- live booking is incremental)."""
        import engine_contract as _ec
        row = self.league.standings.get(team_name)
        if not isinstance(row, dict):
            row = self.league.standings[team_name] = _ec.new_standings_row()
        if "RW" not in row or "ROW" not in row:
            derived = _ec.rw_row_from_results(
                getattr(self, "game_results", None)).get(team_name, {})
            wins = int(row.get("W", 0) or 0)
            row["RW"] = min(int(derived.get("RW", 0) or 0), wins)
            row["ROW"] = min(max(int(derived.get("ROW", 0) or 0),
                                  row["RW"]), wins)
        for k in _ec.STANDINGS_KEYS:
            row.setdefault(k, 0)
        return row

    def _book_standings(self, winner, loser, overtime=False,
                        shootout=False):
        """Book W/L/OTL/RW/ROW/Points for one result (contract)."""
        import engine_contract as _ec
        _ec.apply_standings_result(
            self._standings_row(winner.team_name), True,
            overtime=overtime, shootout=shootout)
        _ec.apply_standings_result(
            self._standings_row(loser.team_name), False,
            overtime=overtime, shootout=shootout)

    def _update_standings_fast(self, home_team, away_team, winner, scores, went_to_ot=False,
                               preseason=False, shootout=False):
        """Fast standings update without complex calculations.

        preseason: exhibitions never touch the table.  shootout
        separates SO wins (W only) from OT wins (ROW) and regulation
        wins (RW+ROW); callers that cannot distinguish pass
        went_to_ot only and the win books as ROW."""
        if preseason:
            return
        home_score, away_score = scores
        loser = away_team if winner == home_team else home_team
        self._book_standings(winner, loser,
                             overtime=bool(went_to_ot or shootout),
                             shootout=bool(shootout))

        # Sync the Team objects too (dashboard/standings UI read
        # team.wins/losses/ot_losses/games_played/goals_for/goals_against).
        try:
            winner.update_record("WIN")
            loser.update_record("LOSS",
                                overtime=bool(went_to_ot or shootout))
            home_team.goals_for = getattr(home_team, 'goals_for', 0) + home_score
            home_team.goals_against = getattr(home_team, 'goals_against', 0) + away_score
            away_team.goals_for = getattr(away_team, 'goals_for', 0) + away_score
            away_team.goals_against = getattr(away_team, 'goals_against', 0) + home_score
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def process_waivers(self):
        """Process waiver claims and update waiver days for all players on waivers."""
        # NHL claim order (CBA Art. 13): lowest points percentage first --
        # previous season's final standings until Nov 1, current standings
        # after that. A club that claims drops to the bottom of the order.
        try:
            import waiver_logic as _wl
            teams_by_ranking = _wl.waiver_priority_order(
                self.league, self.current_date)
        except Exception:
            teams_by_ranking = list(getattr(self.league, "teams", []) or [])
        
        # Perf: cap_headroom is a full-roster charge scan and the
        # merit worst/relief read is a roster scan; both were
        # recomputed for every (wire player x club) pair. Within one
        # process_waivers call they only change when a claim executes
        # (roster mutation), so cache per club and clear on claim.
        _headroom_cache = {}
        _merit_cache = {}

        def _headroom(team):
            _k = id(team)
            _v = _headroom_cache.get(_k)
            if _v is None:
                from salary_cap_system import cap_headroom
                _v = cap_headroom(team)
                _headroom_cache[_k] = _v
            return _v

        def _claim_fits(team, player):
            """Gate headroom vs the player's AAV (bonus included)."""
            try:
                from salary_cap_system import player_aav
                return _headroom(team) >= player_aav(player)
            except Exception:
                return False  # fail closed: unpriceable claim

        claimed_players = []
        for player in self.waiver_list:
            if player in claimed_players:
                continue

            # The 2-day clock ticks in the daily advance (see above); a
            # player is only eligible for claim processing once it has
            # fully elapsed. No same-day claims for fresh placements.
            if player.waiver_days > 0:
                continue
            # PD-13: wire placement inherited from prior AI GM on a
            # now human-claimed club is cancelled -- guest must not lose
            # players before their first decision. Deliberate human
            # placements (stamped) process normally.
            try:
                import game_classes as _gc_wi
                _orig = next((t for t in self.league.teams
                              if t.team_name == player.team_name), None)
                if (_orig is not None and _gc_wi.is_human_managed(_orig)
                        and not getattr(player, 'waiver_placed_by_human', False)):
                    player.on_waivers = False; player.waiver_days = 0
                    if player in (_orig.ahl_roster or []):
                        _orig.ahl_roster.remove(player)
                    if player not in (_orig.roster or []):
                        _orig.roster.append(player)
                    self.add_news(f"{player.full_name}'s waiver placement "
                                  f"cancelled -- {_orig.team_name} is now "
                                  f"human-managed.")
                    continue
            except Exception:
                _log.debug('suppressed exception', exc_info=True)

            # Injured/IR/LTIR wire entries are void: placement is
            # blocked, so this is a legacy/corrupt entry. Cancel the
            # waiver and return him to his club's NHL roster (where
            # IR/LTIR relief accounting lives) -- never claimable,
            # never buried to the AHL while hurt.
            if bool(getattr(player, "is_injured", False)) or str(
                    getattr(player, "ir_status", "None") or "None") \
                    in ("IR", "LTIR"):
                player.on_waivers = False
                player.waiver_days = 0
                try:
                    player.user_claim_pending = False
                    player.mp_claim_teams = []
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                _orig = next((t for t in self.league.teams
                              if t.team_name == player.team_name), None)
                if _orig is not None:
                    for _attr in ("ahl_roster", "prospects"):
                        _lst = getattr(_orig, _attr, None)
                        if isinstance(_lst, list) and player in _lst:
                            _lst.remove(player)
                    if player not in _orig.roster:
                        _orig.roster.append(player)
                self.add_news(
                    f"{player.full_name}'s waiver placement was "
                    f"voided (injured players cannot be waived).")
                continue

            # Clock elapsed: process possible claims
            # Determine claiming team (if any)
            claiming_team = None
            for team in teams_by_ranking:
                # Skip player's current team
                if team.team_name == player.team_name:
                    continue

                # The user's club claims only through a submitted pending
                # claim (WaiversView "Claim" button). Real NHL: claims are
                # due by noon and processed in priority order, so a
                # higher-priority rival beats your claim.
                try:
                    import game_classes as _gc
                    _is_user = bool(_gc.is_human_managed(team))
                except Exception:
                    _is_user = bool(getattr(team, 'is_user_team', False))
                if _is_user:
                    # Pending claims are per-team: the legacy host flag
                    # belongs to the host's own club only, client claims
                    # ride in player.mp_claim_teams.
                    _mp_pending = (getattr(player, "mp_claim_teams", None)
                                   or [])
                    _is_host_club = (team is getattr(self, "user_team",
                                                     None))
                    _claimed = (
                        team.team_name in _mp_pending
                        or (getattr(player, "user_claim_pending", False)
                            and _is_host_club))
                    if (_claimed
                            and len(team.roster) < 23
                            and _claim_fits(team, player)):
                        claiming_team = team
                        break
                    continue
                    
                # Merit claim (pool lane): a full roster no longer
                # blocks claiming a wire player clearly better than the
                # club's worst at his group (perceived overall, fog
                # parity) -- the worst is demoted/waived after the
                # claim. Previously only roster<23 clubs ever claimed,
                # so waived talent cleared to the AHL and stayed buried.
                _merit_claim = False
                try:
                    import roster_limits as _rl_w
                    _grp = _rl_w._pos_group(player)
                    _mk = (id(team), _grp)
                    _mhit = _merit_cache.get(_mk)
                    if _mhit is None:
                        _mates = [q for q in (team.roster or [])
                                  if _rl_w._pos_group(q) == _grp
                                  and _rl_w.has_active_contract(q)
                                  and not _rl_w.is_emergency_filler(q)
                                  and not getattr(q, "on_waivers", False)
                                  and not getattr(q, "is_injured", False)]
                        _worst = min(_mates, key=_rl_w._overall) \
                            if _mates else None
                        _relief = 0
                        if _worst is not None:
                            try:
                                from waiver_logic import \
                                    is_waiver_eligible as _iwe
                                if not _iwe(_worst):
                                    _relief = (
                                        _rl_w._player_nhl_salary(_worst)
                                        - _rl_w._buried_charge(_worst))
                            except Exception:
                                _log.debug("suppressed exception",
                                           exc_info=True)
                        _mhit = (_worst, _relief)
                        _merit_cache[_mk] = _mhit
                    _worst, _relief = _mhit
                    _sal = _rl_w._player_nhl_salary(player)  # AAV
                    _merit_claim = bool(
                        _worst is not None
                        and _rl_w.perceived_overall(player, team)
                        >= _rl_w._overall(_worst) + 3
                        and _headroom(team) + _relief >= _sal)
                    # A merit claim into a full roster must have a
                    # demotable body to send back down (the post-claim
                    # loop excludes injured/IR/NMC); without one the
                    # claim stranded the club at 24 active.
                    if _merit_claim and \
                            _rl_w.active_roster_count(team) >= 23:
                        _merit_claim = any(
                            q is not player
                            and _rl_w.has_active_contract(q)
                            and not _rl_w.is_emergency_filler(q)
                            and not getattr(q, "on_waivers", False)
                            and not getattr(q, "is_injured", False)
                            and str(getattr(q, "ir_status", "None")
                                    or "None") not in ("IR", "LTIR")
                            and not bool(getattr(
                                getattr(q, "contract", None),
                                "no_movement_clause", False))
                            for q in (team.roster or []))
                except Exception:
                    _merit_claim = False
                if _merit_claim:
                    claiming_team = team
                    break
                # Check if team is interested (based on player quality and team needs)
                if len(team.roster) < 23 and _claim_fits(team, player):
                    # Calculate team interest based on player quality vs. team needs
                    # Gate D (2026-12-25): perceived overall, not sealed
                    # true -- the merit path above already reads belief;
                    # this path priced claims off true rating at
                    # min(.9, ovr/100), so a 70 OVR fringe on a bad
                    # contract was claimed ~70% by the first club with
                    # a roster slot and cap room (free salary dump).
                    try:
                        import roster_limits as _rl_w2
                        player_rating = _rl_w2.perceived_overall(
                            player, team)
                    except Exception:
                        # Fail closed (pass 4): belief prior, never the
                        # sealed true overall the old fallback priced.
                        from scouting_profiles import (
                            belief_overall_fail_closed)
                        player_rating = belief_overall_fail_closed(
                            player, team=team)
                    position_need = 1.0  # Default need
                    
                    # Check position needs
                    if player.primary_position == PlayerPosition.GOALIE:
                        goalies = [p for p in team.roster if p.primary_position == PlayerPosition.GOALIE]
                        if len(goalies) < 2:
                            position_need = 1.5  # High need for goalies
                    elif player.primary_position in [PlayerPosition.CENTER, PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]:
                        forwards = [p for p in team.roster if p.primary_position in [PlayerPosition.CENTER, PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]]
                        if len(forwards) < 12:
                            position_need = 1.3  # Need forwards
                    else:  # Defensemen
                        defensemen = [p for p in team.roster if p.primary_position in [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE]]
                        if len(defensemen) < 6:
                            position_need = 1.3  # Need defensemen
                            
                    # Claim interest scales with perceived quality
                    # above replacement level and is taxed when the
                    # contract is an anchor vs perceived expectation
                    # (banded salary_band, never exact-ratio talent
                    # signal): waiving a bad deal is not a free dump.
                    claim_chance = max(
                        0.0, min(0.85, (player_rating - 62) / 40.0)) \
                        * position_need
                    try:
                        from trade_engine import salary_band as _sb_w
                        _band_w = _sb_w(player, team)
                        if _band_w == "anchor":
                            claim_chance *= 0.15
                        elif _band_w == "pricey":
                            claim_chance *= 0.45
                        elif _band_w == "bargain":
                            claim_chance *= 1.25
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    claim_chance = min(0.9, claim_chance)
                    
                    if random.random() < claim_chance:
                        claiming_team = team
                        break
            
            # Process claim if a team is interested
            if claiming_team and self._execute_waiver_claim(
                    player, claiming_team):
                _headroom_cache.clear()
                _merit_cache.clear()
                # Merit claim into a full roster: demote/waive the worst
                # (never the claimed player) back to 23 active.
                try:
                    import roster_limits as _rl_c
                    _is_user_c = bool(getattr(
                        claiming_team, "is_user_team", False))
                    while not _is_user_c and \
                            _rl_c.active_roster_count(claiming_team) > 23:
                        _cands = [q for q in (claiming_team.roster or [])
                                  if q is not player
                                  and _rl_c.has_active_contract(q)
                                  and not _rl_c.is_emergency_filler(q)
                                  and not getattr(q, "on_waivers", False)
                                  and not getattr(q, "is_injured", False)
                                  and str(getattr(q, "ir_status", "None")
                                          or "None")
                                  not in ("IR", "LTIR")
                                  and not bool(getattr(
                                      getattr(q, "contract", None),
                                      "no_movement_clause", False))]
                        if not _cands:
                            break
                        _worst_c = min(_cands, key=_rl_c._overall)
                        try:
                            from waiver_logic import is_waiver_eligible \
                                as _iwe_c
                            _wire_c = bool(_iwe_c(_worst_c))
                        except Exception:
                            _wire_c = False
                        if _wire_c:
                            import waiver_system as _ws_c
                            if not _ws_c.place_on_waivers(
                                    claiming_team, _worst_c,
                                    league=self.league, app=self):
                                break
                        else:
                            claiming_team.roster.remove(_worst_c)
                            if _worst_c not in claiming_team.ahl_roster:
                                claiming_team.ahl_roster.append(_worst_c)
                            try:
                                import ahl_system as _ahl_c
                                _ahl_c.stamp_ahl_assignment(_worst_c)
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

                # Mark as claimed
                claimed_players.append(player)
                # Priority is spent immediately, within this pass too:
                # teams_by_ranking was computed once, so without this
                # the top-priority club swept every wire player in a
                # single Mon/Thu run before note_waiver_claim's
                # demotion ever took effect (async MP already spends
                # priority per claim in-round).
                if claiming_team in teams_by_ranking:
                    teams_by_ranking.remove(claiming_team)
                    teams_by_ranking.append(claiming_team)
            else:
                # Player cleared waivers
                player.waiver_days = 0
                player.on_waivers = False
                # PD-21: clearing (re-)waivers lifts the claim-and-bury
                # gate -- the AHL assignment below is the legal bury.
                try:
                    import exploit_rulings_pd21 as _pd21_clear
                    _pd21_clear.clear_waiver_claim_stamp(player)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # on_waivers flip changes merit-mate eligibility.
                _merit_cache.clear()
                # A pending user claim that never fired (roster filled or
                # cap evaporated before processing) lapses quietly.
                if getattr(player, "user_claim_pending", False):
                    try:
                        player.user_claim_pending = False
                        self.add_news(
                            f"Your waiver claim for {player.full_name} "
                            f"lapsed (roster or cap space changed).")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                try:
                    _lapsed = list(getattr(player, "mp_claim_teams", None)
                                   or [])
                except Exception:
                    _lapsed = []
                for _loser in _lapsed:
                    try:
                        self.add_news(
                            f"{_loser}'s waiver claim for "
                            f"{player.full_name} lapsed (roster or cap "
                            f"space changed before processing).")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                try:
                    player.mp_claim_teams = []
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                
                # Add to original team's AHL roster on clearance: waiving is
                # always a demotion move (cap burial or AHL shuttle), for
                # AI clubs exactly as for the user's. (BUG-019: AI clubs
                # now use the wire, so this branch fires for them too.)
                original_team = next((t for t in self.league.teams if t.team_name == player.team_name), None)
                if original_team and hasattr(original_team, 'ahl_roster'):
                    if player in original_team.roster:
                        original_team.roster.remove(player)
                    # CHL-NHL agreement: a cleared under-20 CHL prospect
                    # who isn't AHL-eligible (new CBA: 19-year-old
                    # first-rounders excepted) goes back to junior, not
                    # the AHL.
                    try:
                        import game_classes as _gcw
                        _to_junior = (
                            getattr(player, "contract", None) is not None
                            and _gcw.junior_track_of(player) == "CHL"
                            and not _gcw.prospect_ahl_eligible(player))
                    except Exception:
                        _to_junior = False
                    if _to_junior:
                        try:
                            player.playing_where = \
                                _gcw.junior_assignment_label(player)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        if player not in original_team.prospects:
                            original_team.prospects.append(player)
                    else:
                        if player not in original_team.ahl_roster:
                            original_team.ahl_roster.append(player)
                        # Jersey number: the drafted prospect wants his
                        # favorite -- preferred, else second choice, else
                        # first free legal number in the org pool.
                        try:
                            import immortality as _im_arr
                            _im_arr.assign_arrival_number(
                                original_team, player,
                                int(getattr(getattr(self, "league", None),
                                            "season_year", 2026) or 2026))
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                        # New-CBA paper-transaction rule: the assignment
                        # stamps the recall gate -- he must play an AHL
                        # game before he can come back up.
                        try:
                            import ahl_system as _ahl_stamp2
                            _ahl_stamp2.stamp_ahl_assignment(player)
                        except Exception:
                            _log.debug("suppressed exception", exc_info=True)
                else:
                    _to_junior = False
                # Clearance is league news regardless of who runs the club.
                if _to_junior:
                    self.add_news(
                        f"{player.full_name} cleared waivers and was "
                        f"returned to junior.")
                else:
                    self.add_news(f"{player.full_name} cleared waivers.")

        # Remove claimed players from waiver list -- unless the
        # claimant already re-waived him this same pass (merit-claim
        # demotion of a just-claimed player): he is back on the wire
        # with a fresh clock and must stay listed or he orphans
        # (on_waivers=True, never ticks, never resolves).
        for player in claimed_players:
            if player in self.waiver_list and \
                    not getattr(player, "on_waivers", False):
                self.waiver_list.remove(player)

        # Remove players who cleared waivers (on_waivers=False now).
        # Players whose clock hit 0 but who await the next Mon/Thu
        # processing stay listed -- the shed already ended when the
        # clock elapsed.
        self.waiver_list = [p for p in self.waiver_list if p.on_waivers]
        
        # Update any open waiver windows
        if 'waivers' in self.open_windows and self.open_windows['waivers'].winfo_exists():
            self.open_windows['waivers'].populate_eligible_players()
            self.open_windows['waivers'].populate_waiver_wire()

    def process_scouting_assignments(self):
        """Process all active scouting assignments for the day.

        Ported from HockeyManagerGUI.process_scouting_assignments (main.py);
        Tk window refresh replaced with the _ui_notify hook.
        """
        import random
        assignments = getattr(self, "scouting_assignments", None)
        if not assignments:
            return  # No assignments to process
        user_team = getattr(self, "user_team", None)
        if user_team is None:
            return
        if not hasattr(user_team, "scouting_reports"):
            user_team.scouting_reports = {}

        # Each day, scouts have a chance to watch the players they're assigned to
        for player, scout in list(assignments.items()):
            try:
                pid = getattr(player, "id", None) or getattr(player, "player_id", None)
                # Check if player already has a scouting report
                if pid not in user_team.scouting_reports:
                    # Create new report if none exists
                    user_team.scouting_reports[pid] = ScoutingReport(
                        player=player,
                        scout=scout
                    )

                # Get the existing report
                report = user_team.scouting_reports[pid]

                # Determine if scout makes progress today (random chance)
                # Better scouts work faster
                scout_efficiency = (getattr(scout, "judging_player_ability", 50)
                                    + getattr(scout, "judging_player_potential", 50)) / 40
                viewing_chance = 0.25 * scout_efficiency  # 25% base chance adjusted by scout skill

                if random.random() < viewing_chance:
                    # Scout viewed the player today, update the report
                    report.update_report(player, scout)

                    # Once a report reaches 'A' accuracy, remove the assignment
                    if getattr(report, "accuracy", None) == 'A':
                        del assignments[player]

                        # Add a news item
                        news_item = {
                            'date': self.current_date,
                            'type': 'scouting',
                            'story': f"Scouting Report: {getattr(scout, 'full_name', 'A scout')} has completed a comprehensive "
                            + f"evaluation of {getattr(player, 'full_name', 'a prospect')}. "
                            + f"Projected potential: {getattr(report, 'scouted_potential', 'unknown')}."
                        }
                        self.news_log.append(news_item)
            except Exception:
                continue

        # Notify UI (native Qt or Tk) to refresh any open scouting view
        try:
            self._ui_notify("scouting_reports_updated", {})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _audit_season_slate(self):
        """SLATE GUARANTEE, Part 2 (2026-10-02, BUG-003/004/005).

        Compare every NHL club's games played against its ACTUALLY
        SCHEDULED regular-season games (counted from league.schedule).
        This is version-proof: an 82-game schedule expects 82 even when
        the code default has moved to 84 (mid-save slate changes must not
        halt a legitimately completed season). Dropped games are still
        caught -- played < scheduled flags regardless of slate length.
        Falls back to season_games_count when the schedule is unavailable.
        Returns [(team_name, gp, target)] -- [] when the season is whole.
        A club missing from the standings entirely counts as 0 GP.
        """
        shortfalls = []
        try:
            _lg = getattr(self, 'league', None)
            _standings = getattr(_lg, 'standings', None) or {}
            _nhl_names = {t.team_name
                          for t in (getattr(_lg, 'teams', None) or [])
                          if getattr(t, 'league_name', '')
                          == 'National Hockey League'}

            # Count scheduled regular-season NHL games per team.
            _scheduled = {}
            try:
                for _e in (getattr(_lg, 'schedule', None) or []):
                    if not isinstance(_e, dict):
                        continue
                    if _e.get('preseason'):
                        continue
                    # BUG-002 fix (2026-10-03): playoff games are not
                    # regular-season games; they must not count toward
                    # the 84-game slate target.
                    if _e.get('playoff'):
                        continue
                    _h = _e.get('home_team')
                    _a = _e.get('away_team')
                    _hn = (getattr(_h, 'team_name', None)
                           or (str(_h) if _h else None))
                    _an = (getattr(_a, 'team_name', None)
                           or (str(_a) if _a else None))
                    for _nm in (_hn, _an):
                        if _nm in _nhl_names:
                            _scheduled[_nm] = _scheduled.get(_nm, 0) + 1
            except Exception:
                _scheduled = {}

            # Fallback target when the schedule can't be counted.
            _fallback = getattr(_lg, 'season_games_count', None)
            if _fallback is None:
                _fallback = getattr(self, 'season_games_count', 82)
            _fallback = _fallback or 82

            def _gp(stats):
                return (stats.get('W', stats.get('Wins', 0))
                        + stats.get('L', stats.get('Losses', 0))
                        + stats.get('OTL', 0))

            for _name in sorted(_nhl_names):
                _played = _gp(_standings.get(_name) or {})
                _expect = _scheduled.get(_name, _fallback)
                if _played < _expect:
                    shortfalls.append((_name, _played, _expect))
        except Exception as _e:
            print(f"Season slate audit failed (non-fatal): {_e}")
        return shortfalls

    def _handle_slate_shortfall(self, shortfalls):
        """Loud stop for a short season slate. Never silent, never a stall.

        Prints a banner naming every short club and its deficit, writes it
        to the news log, and creates an inbox item for the user. Then
        blocks loudly:
          - headless/bulk mode: raises SeasonIntegrityError with the full
            shortfall detail (no GUI exists to show a blocker card);
          - GUI mode: arms the 'season_integrity' day-blocker (picked up by
            get_continue_state on the next Continue press) and returns, so
            end_of_season bails BEFORE the season-end guard is set. An
            exception here would propagate out of end_of_season through
            simulate_day -- whose outer try has only a `finally`, no
            `except` -- into tkinter's callback handler: an ugly stderr
            traceback with no blocking behavior and a re-press loop.
        """
        _lines = [f"{_n}: {_gp}/{_t} (short {_t - _gp})"
                  for _n, _gp, _t in shortfalls]
        _detail = "; ".join(_lines)
        _banner = ("\n"
                   "🚨🚨🚨 SEASON SLATE SHORTFALL -- SEASON HALTED 🚨🚨🚨\n"
                   "The regular season ended with clubs short of their "
                   "scheduled games:\n"
                   + "\n".join(f"  • {_l}" for _l in _lines) + "\n"
                   "This is a data-integrity stop: awards, playoffs and the "
                   "offseason will NOT run on a short slate.\n"
                   "🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨\n")
        print(_banner)
        try:
            _nl = getattr(self, 'news_log', None)
            if isinstance(_nl, list):
                _nl.append({
                    'date': getattr(self, 'current_date', None),
                    'story': (f"🚨 Season integrity stop: slate shortfall -- "
                              f"{_detail}. The season cannot advance until "
                              f"the missing games are investigated.")})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            _ut = getattr(self, 'user_team', None)
            if _ut is not None and getattr(_ut, 'inbox', None) is not None:
                from game_classes import EmailMessage
                _ut.inbox.add_message(EmailMessage(
                    sender="League Office",
                    sender_type="League",
                    subject="🚨 Season integrity stop: season slate shortfall",
                    content=("Commissioner's Office -- URGENT\n\n"
                             "The regular season has ended with clubs short "
                             "of their scheduled games:\n\n"
                             + "\n".join(f"• {_l}" for _l in _lines) + "\n\n"
                             "The season is HALTED: no awards, no playoffs, "
                             "no offseason until this is resolved. This is a "
                             "data-integrity stop, not a task you can complete "
                             "in the UI -- report it so the missing games can "
                             "be investigated and restored."),
                    date_sent=getattr(self, 'current_date', None) or date.today(),
                    is_important=True,
                    is_urgent=True,
                    category="League",
                    priority=4,
                    requires_response=False,
                ))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if getattr(self, '_bulk_simming', False):
            raise SeasonIntegrityError(
                f"Season slate shortfall -- season halted: {_detail}")
        # GUI mode: arm the day-blocker; the next Continue press shows it
        # via get_continue_state instead of re-entering end_of_season.
        try:
            self._season_integrity_shortfall = [
                (str(_n), int(_gp), int(_t)) for _n, _gp, _t in shortfalls]
        except Exception:
            self._season_integrity_shortfall = True

    def _conduct_vezina_vote(self):
        """Run the Vezina Trophy GM vote: 31 AI GMs + the human ballot.

        Runs once per season at the end of the regular season, before
        reputations/trophy cases are banked. The 5-3-1 tally decides the
        winner; the result is stored on the league (persisted in saves)
        so the awards calculator, ceremony, and history book all agree.
        In bulk-sim mode the human ballot auto-fills from the model.
        """
        league = getattr(self, "league", None)
        if league is None:
            return
        season_year = int(getattr(league, "season_year", 0) or 0)
        votes = getattr(league, "vezina_votes", None) or {}
        if str(season_year) in votes:
            return  # already voted this season
        try:
            import awards_race as ar
        except ImportError:
            return
        teams = list(getattr(league, "teams", []) or [])
        players = [p for t in teams for p in (getattr(t, "roster", None) or [])]
        goalies = [p for p in players if "GOALIE" in str(
            getattr(getattr(p, "primary_position", None), "name", ""))]
        try:
            candidates = ar.vezina_race(goalies)
        except Exception:
            candidates = []
        if not candidates:
            return
        team_pct = {}
        for t in teams:
            gp = getattr(t, "games_played", 0) or 0
            pts = getattr(t, "points", 0) or 0
            team_pct[getattr(t, "team_name", "")] = (
                pts / (2 * gp)) if gp else 0.5

        user_team = getattr(self, "user_team", None)
        user_name = getattr(user_team, "team_name", "") if user_team else ""
        ballots = []
        # 31 AI GMs vote their boards.
        for t in teams:
            if getattr(t, "team_name", "") == user_name:
                continue
            try:
                b = ar.gm_vezina_ballot(t, candidates, team_pct,
                                        season_year)
                if b:
                    ballots.append(b)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # The human GM's ballot (auto-filled when bulk simming).
        try:
            if getattr(self, "_bulk_simming", False):
                human = [r.get("player") for r in candidates[:3]]
            else:
                ac = importlib.import_module("awards_ceremony")
                human = ac.collect_human_vezina_ballot(self, candidates)
            if human:
                ballots.append(human)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            winner, results = ar.tally_vezina_ballots(ballots, candidates)
        except Exception:
            return
        if winner is None:
            return
        try:
            wid = int(getattr(winner, "id", -1) or -1)
        except Exception:
            wid = -1
        votes[str(season_year)] = {
            "winner_id": wid,
            "winner_name": getattr(winner, "full_name",
                                   getattr(winner, "name", "?")),
            "ballots": len(ballots),
            "runner_up": (getattr(results[1]["player"], "full_name",
                                         "?") if len(results) > 1 else ""),
        }
        try:
            league.vezina_votes = votes
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # News: the vote happened.
        try:
            self.add_news(
                f"Vezina Trophy vote: {votes[str(season_year)]['winner_name']} "
                f"wins the 5-3-1 ballot of {len(ballots)} GMs.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _update_player_reputations(self):
        """End-of-regular-season player reputation update.

        Runs once per season (guarded by _reputation_updated_for_season, since
        end_of_season can re-fire after the playoffs). Reads p.stats BEFORE
        league.end_of_season() wipes them -- do not move this call later in
        the season lifecycle.
        """
        if getattr(self, '_reputation_updated_for_season', None) == self.league.season_year:
            return
        try:
            import reputation_system as rs
        except ImportError:
            return
        all_players = [p for t in self.league.teams for p in t.roster]
        if not all_players:
            return
        # Map award display names -> reputation_system award keys
        awards = self._calculate_season_awards(all_players)
        # Store awards centrally so they can be verified later (after stats wipe).
        # Keyed by season year for the recap system.
        try:
            if not hasattr(self.league, 'season_awards_history'):
                self.league.season_awards_history = {}
            season_key = str(getattr(self.league, "season_year", 0))
            # Only store if we got actual winners (not empty)
            if awards and any((v or {}).get("name") for v in awards.values() if isinstance(v, dict)):
                self.league.season_awards_history[season_key] = {
                    k: {"name": (v or {}).get("name"), "team": (v or {}).get("team")}
                    for k, v in awards.items() if isinstance(v, dict)
                }
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        award_key_map = {
            'Hart Trophy (MVP)': 'hart',
            'Ted Lindsay Award (Most Outstanding Player)': 'ted_lindsay',
            'Art Ross Trophy (Scoring Leader)': 'art_ross',
            'Maurice "Rocket" Richard Trophy': 'rocket',
            'Vezina Trophy (Best Goalie)': 'vezina',
            'Norris Trophy (Best Defenseman)': 'norris',
            'Selke Trophy (Defensive Forward)': 'selke',
            'Lady Byng Trophy (Sportsmanship)': 'lady_byng',
            'Calder Trophy (Rookie of the Year)': 'calder',
        }
        name_to_awards = {}
        for display, key in award_key_map.items():
            info = awards.get(display)
            if info and info.get('name'):
                name_to_awards.setdefault(info['name'], []).append(key)
        # League-average points per game (skaters only)
        skaters = [p for p in all_players
                   if 'GOALIE' not in getattr(getattr(p, 'primary_position', None), 'name', '')]
        total_pts = sum(getattr(getattr(p, 'stats', None), 'points', 0) or 0 for p in skaters)
        total_gp = sum(getattr(getattr(p, 'stats', None), 'games_played', 0) or 0 for p in skaters)
        league_avg_ppg = (total_pts / total_gp) if total_gp else 0.8
        for team in self.league.teams:
            for p in team.roster:
                pstats = getattr(p, 'stats', None)
                rs.update_player_reputation(
                    p,
                    season_points=getattr(pstats, 'points', 0) or 0,
                    games_played=getattr(pstats, 'games_played', 0) or 0,
                    league_avg_ppg=league_avg_ppg,
                    awards=name_to_awards.get(p.full_name, []),
                )
                # Trophy case: bank each season award onto the winner,
                # labeled by ceremony year (e.g. "2027" for the 2026-27
                # season). Idempotent -- re-runs never duplicate.
                for _akey in name_to_awards.get(p.full_name, []):
                    try:
                        import accolades as _acc
                        _acc.bank_accolade(
                            p, _akey,
                            str(getattr(self.league, "season_year", 0) + 1))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Award bump: a player still on the development path
                # (age < 27) who wins a major award proves the ceiling was
                # wrong -- potential jumps one full letter grade (C+ -> B+).
                # One bump per season max, no matter how many trophies.
                _major = {'calder', 'conn_smythe', 'norris', 'rocket',
                          'art_ross', 'vezina', 'ted_lindsay'}
                _won = [a for a in name_to_awards.get(p.full_name, [])
                        if a in _major]
                # Conn Smythe is decided at Cup time, not in the regular-
                # season calculator -- check the bracket too.
                if 'conn_smythe' not in _won:
                    try:
                        _br = getattr(self, '_playoff_bracket', None)
                        _sn = getattr(_br, 'conn_smythe_name', None)
                        if _sn and _sn == p.full_name:
                            _won.append('conn_smythe')
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _won and getattr(p, 'age', 99) < 27:
                    try:
                        _bumped, _old, _new = p.bump_potential_full_grade()
                        if _bumped:
                            try:
                                _anames = {
                                    'calder': 'Calder Trophy',
                                    'conn_smythe': 'Conn Smythe Trophy',
                                    'norris': 'Norris Trophy',
                                    'rocket': 'Rocket Richard Trophy',
                                    'art_ross': 'Art Ross Trophy',
                                    'vezina': 'Vezina Trophy',
                                    'ted_lindsay': 'Ted Lindsay Award'}
                                _lbl = _anames.get(_won[0], 'major award')
                                self.add_news(
                                    f"🏆 {p.full_name} wins the {_lbl}! "
                                    f"Potential rises from {_old} to {_new}.")
                            except Exception:
                                _log.debug("suppressed exception", exc_info=True)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
        self._reputation_updated_for_season = self.league.season_year

    def _playoffs_complete(self) -> bool:
        """True once a Stanley Cup champion has been decided."""
        try:
            w = (getattr(self, 'open_windows', None) or {}).get('playoffs')
            if w is not None and w.winfo_exists():
                bracket = getattr(w, 'playoff_bracket', None)
                _lb = getattr(getattr(self, 'league', None),
                              'playoff_bracket', None)
                # BUG-REVIEW-002: the playoffs view is never torn down, so a
                # DECIDED bracket from a previous season can linger on it.
                # Only trust the view's bracket when it IS the league's live
                # bracket (identity is the invariant _generate_bracket
                # establishes); otherwise a stale view silently skips the
                # entire postseason.
                if (bracket is not None and bracket is _lb
                        and getattr(bracket, 'stanley_cup_champion', None)):
                    return True
            lb = getattr(getattr(self, 'league', None), 'playoff_bracket', None)
            if lb is not None and getattr(lb, 'stanley_cup_champion', None):
                return True
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return False

    def _ensure_playoff_bracket(self):
        """Return the league's live playoff bracket, generating it if needed.

        Canonical bracket generator for every UI: reuses
        playoff_system.PlayoffBracket (the same generator Tk's
        PlayoffView._generate_bracket wraps), attaches it to the league,
        and points bracket.app at this manager for the date-aware sim
        paths. Idempotent: an existing league bracket that already holds
        real series is returned untouched (a decided champion included --
        callers must check _playoffs_complete() themselves).

        This is what the native playoffs screen lacks: it only READS
        league.playoff_bracket, so an interactive "yes" with no bracket
        generated re-opened an empty screen forever (Priority 1 bug #1).
        Generating here -- before the screen opens -- fixes every UI at
        the source instead of porting a generator per UI.
        """
        PlayoffBracket = importlib.import_module("playoff_system").PlayoffBracket
        league = getattr(self, "league", None)
        if league is None:
            return None
        bracket = getattr(league, "playoff_bracket", None)
        try:
            _has = bracket is not None and any(
                bracket.playoff_series.get(r)
                for r in PlayoffBracket.ROUND_ORDER)
            # Year-2+: a bracket stamped for a previous season is stale
            # (automation reused last year's crowned bracket forever).
            _stamp = getattr(bracket, 'season_year', None)
            if _has and _stamp is not None and \
                    _stamp != getattr(league, 'season_year', None):
                _has = False
        except Exception:
            _has = False
        if not _has:
            bracket = PlayoffBracket(league)
            try:
                bracket.app = self
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            bracket.generate_playoff_bracket()
            try:
                league.playoff_bracket = bracket
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return bracket

    def _simulate_playoffs_headless(self):
        """Generate + simulate the playoff bracket without a GUI window.

        Headless fallback for the bulk-sim season-end path (playthrough
        B2, 2026-10-01). Mirrors PlayoffView._generate_bracket (bracket
        attached to the league, app set for date-aware sim paths) and the
        synchronous _run_games loop from _simulate_all_playoffs; the
        existing _playoffs_complete() then sees the league bracket's
        champion. Additive: the windowed path is untouched.
        """
        PlayoffBracket = importlib.import_module("playoff_system").PlayoffBracket
        bracket = self._ensure_playoff_bracket()
        if bracket is None:
            return
        try:
            # Pack fields play fewer (or more) rounds than the NHL 4.
            rounds = bracket.round_plan_keys()
        except Exception:
            rounds = PlayoffBracket.ROUND_ORDER
        for round_name in rounds:
            try:
                bracket.current_round = round_name
                for series in (bracket.playoff_series.get(round_name) or []):
                    # Guard against a game sim that keeps failing: cap
                    # attempts, then force-complete the series so the
                    # postseason can never stall the day loop.
                    _attempts = 0
                    while not series.is_complete and _attempts < 14:
                        _attempts += 1
                        try:
                            bracket.simulate_playoff_game(series)
                        except Exception as _e:
                            # Last-resort fallback: the full sim failed
                            # (e.g., a roster edge case). Award the game
                            # to the home team so the series progresses.
                            # Rare, logged, and better than a soft-lock.
                            try:
                                _home_is_t1 = (
                                    series.home_team_for_game(
                                        series.games_played + 1)
                                    is series.team1)
                                series.add_game_result(
                                    _home_is_t1,
                                    {"fallback": True,
                                     "reason": str(_e)[:120]})
                            except Exception:
                                break
                bracket.advance_to_next_round(round_name)
            except Exception:
                # Don't abort the entire postseason on a round error;
                # continue to the next round.
                continue
        try:
            import headlines
            headlines.drain_bracket_headlines(self, bracket)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _quick_sim_playoffs_to_offseason(self):
        """Declined playoffs (or no UI to ask): decide the tournament
        headless, then roll to the offseason ONLY if a champion was
        crowned.

        Uses the hardened _simulate_playoffs_headless() (per-game
        try/except, 14-attempt cap, force-complete fallback) -- the
        fragile duplicate _quick_sim_playoffs_headless() is gone, so a
        poisoned game sim can never silently abort the postseason. The
        _start_offseason() call is gated on _playoffs_complete(): if the
        bracket still has no champion, the offseason does NOT start with
        a blank champion. Instead a loud news item + log line records
        the failure and the season stays parked at season end, where the
        end_of_season re-entry path can re-ask / re-drive the bracket
        instead of corrupting league history.
        """
        try:
            self._simulate_playoffs_headless()
        except Exception as _e:
            print(f"[playoffs] headless quick-sim raised: {_e}")
        if self._playoffs_complete():
            self._start_offseason()
            return True
        _msg = ("Playoff quick-sim could not crown a Stanley Cup "
                "champion; the season stays parked at season end until "
                "the bracket completes -- no offseason will start with "
                "a blank champion.")
        try:
            self.add_news(_msg)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        print(f"[playoffs] QUICK-SIM FAILURE: {_msg}")
        return False

    def _show_season_summary(self):
        """Display end of season summary with stats and awards.
        Native: use _ui_notify instead of Tkinter popup (was crashing headless sims)."""
        try:
            season_str = f"{self.league.season_year}-{self.league.season_year + 1}"
            self._ui_notify("info", "Season Complete",
                f"{season_str} season has ended. Awards and summaries available in History.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
    def open_playoffs_window(self):
        """Open the NHL Playoffs window (UI-safe: routes via _ui_notify)."""
        self._ui_notify('open_screen', screen='playoffs', title='Playoffs')
        return None

# === Multiplayer event handling (extracted from main.py) ===

# Bot #19: these were on HockeyManagerGUI; the native UI uses a

# bare GameManager, so they live here now. Tk dialogs converted

# to _ui_notify calls; the native UI layer implements them.



    def _apply_management_action(self, action, params, team, manager):
        """Dispatch a Phase-2 management action to its canonical handler."""
        handler = {
            "sign_free_agent": self._mp_sign_free_agent,
            "release_player": self._mp_release_player,
            "send_to_minors": self._mp_send_to_minors,
            "call_up": self._mp_call_up,
            "return_to_junior": self._mp_return_to_junior,
            "claim_waivers": self._mp_claim_waivers,
            "place_on_waivers": self._mp_place_on_waivers,
            "answer_ai_offer": self._mp_answer_ai_offer,
            "rfa_qualify": self._mp_rfa_qualify,
            "staff_renew": self._mp_staff_renew,
            "offer_sheet_match": self._mp_offer_sheet_match,
            "offer_sheet_trade_alt": self._mp_offer_sheet_trade_alt,
            "arbitration_walkaway": self._mp_arbitration_walkaway,
            "coach_checkin": self._mp_coach_checkin,
            "emergency_fill": self._mp_emergency_fill,
            "owner_meeting": self._mp_owner_meeting,
            "fantasy_draft_pick": self._mp_fantasy_draft_pick,
            "buyout_player": self._mp_buyout_player,
            "extend_contract": self._mp_extend_contract,
            "hire_staff": self._mp_hire_staff,
            "fire_staff": self._mp_fire_staff,
            "assign_scout": self._mp_assign_scout,
            "set_practice": self._mp_set_practice,
            "start_practice_plan": self._mp_start_practice_plan,
            "offer_sheet": self._mp_offer_sheet,
            "request_save": self._mp_request_save,
            "practice_session": self._mp_practice_session,
            "team_talk": self._mp_team_talk,
            "press_conference": self._mp_press_conference,
            "propose_trade": self._mp_propose_trade,
            "draft_pick": self._mp_draft_pick,
            "set_captaincy": self._mp_set_captaincy,
            "set_trade_block": self._mp_set_trade_block,
            "set_season_goal": self._mp_set_season_goal,
            "set_offseason_program": self._mp_set_offseason_program,
        }.get(action)
        if handler is None:
            return False, f"unsupported action: {action}"
        try:
            return handler(params, team, manager)
        except Exception as e:
            print(f"MP action {action} failed: {e}")
            return False, f"{action} failed: {e}"

    def _apply_morale_action(self, action, params, team):
        """Apply a client's morale/coaching-room intent to canonical state.

        Runs on the host's main thread. net_host already verified the client
        owns team_id; here we validate shapes/values and run the same
        reputation_system functions the host's own Morale window uses, so a
        remote GM gets identical behavior. Returns (ok, detail).
        """
        import reputation_system as rs
        coach = self._mp_head_coach(team)
        if coach is None:
            return False, "no head coach on staff"
        roster = list(getattr(team, "roster", []) or [])

        def _find_player(pid):
            for pl in roster:
                if str(getattr(pl, "id", "")) == str(pid):
                    return pl
            return None

        try:
            if action == "advise_coach":
                key = str(params.get("advice_type", ""))
                if key not in rs.ADVICE_TYPES:
                    return False, f"unknown advice: {key!r}"
                target = None
                if key == "feature_player":
                    target = _find_player(params.get("target_player_id"))
                    if target is None:
                        return False, "player not on your roster"
                out = rs.advise_coach(coach, key, team, roster,
                                      target_player=target)
            elif action == "unfeature_player":
                pl = _find_player(params.get("player_id"))
                if pl is None:
                    return False, "player not on your roster"
                out = rs.unfeature_player(coach, pl, team)
            elif action == "team_event":
                ev = str(params.get("event", ""))
                if ev == "gm_backing":
                    # Public vote of confidence: mirrors the local
                    # Morale-window path (media_engine.gm_public_backing(
                    # league, team, "room", user_triggered=True)). Mainline
                    # morale_window.py has this same gap -- wiring it here
                    # is a strict improvement over mainline.
                    import media_engine as _me
                    out = _me.gm_public_backing(self.league, team, "room",
                                                user_triggered=True)
                else:
                    fn = {"bag_skate": rs.apply_bag_skate,
                          "inspiring_speech": rs.apply_inspiring_speech,
                          "great_practice": rs.apply_great_practice}.get(ev)
                    if fn is None:
                        return False, f"unknown team event: {ev!r}"
                    out = fn(team, coach, roster)
            elif action == "set_line_control":
                holder = str(params.get("holder", ""))
                if holder not in ("coach", "gm"):
                    return False, "holder must be coach or gm"
                approach = str(params.get("approach", "seize"))
                if approach not in ("discuss", "seize"):
                    return False, "approach must be discuss or seize"
                out = rs.set_line_control(team, holder,
                                          self._mp_team_context(team),
                                          roster, coach=coach,
                                          approach=approach)
            else:
                return False, f"unsupported action: {action}"
        except Exception as e:
            return False, f"action failed: {e}"
        text = out.get("text", "") if isinstance(out, dict) else ""
        return True, (text[:300] if text else "done")

    def _apply_multiplayer_action(self, action, params, manager):
        """Apply a client's management intent to the canonical state.

        Returns (ok, detail). Runs on the main thread, called from the
        host's event poll after net_host validated ownership/shape.

        Phase-2 scoping:
        * set_lines / set_tactics propagate: the host applies the client's
          lineup/tactics to the canonical team objects (validated, flattened
          like the SP editor) and they ride the next STATE_SYNC to the sim.
        * Roster/cap mutations (signings, trades, call-ups) are the
          Phase-1b game-logic surface: validated stubs below. Each real
          handler mutates the host's canonical objects and returns
          (True, summary) or (False, reason).
        """
        team_id = params.get("team_id", "")
        team = self._mp_find_team(team_id)
        if team is None:
            return False, f"unknown team: {team_id}"
        if action in ("set_lines", "set_tactics"):
            handler = {"set_lines": self._mp_set_lines,
                       "set_tactics": self._mp_set_tactics}[action]
            try:
                return handler(params, team, manager)
            except Exception as e:
                print(f"MP action {action} failed: {e}")
                return False, f"{action} failed: {e}"
        if action in ("advise_coach", "unfeature_player", "team_event",
                      "set_line_control"):
            return self._apply_morale_action(action, params, team)
        if action in ("declare_rivalry", "renounce_rivalry"):
            return self._apply_rivalry_action(action, params, team)
        if action in ("sign_free_agent", "propose_trade", "release_player",
                      "send_to_minors", "call_up", "claim_waivers",
                      "buyout_player", "extend_contract", "hire_staff",
                      "fire_staff", "assign_scout", "set_practice",
                      "team_talk", "press_conference", "draft_pick",
                      # Adversarial sweep 2026-10-05: these were in
                      # SUPPORTED_ACTIONS with working handlers + UI
                      # routes, but this gate dropped them as
                      # "unsupported". ntc_waiver_answer / trade_response
                      # stay out: they ride dedicated message types.
                      "set_captaincy", "set_trade_block",
                      "return_to_junior", "practice_session",
                      "start_practice_plan", "offer_sheet",
                      "request_save", "place_on_waivers",
                      "answer_ai_offer", "rfa_qualify", "staff_renew",
                      "offer_sheet_match", "offer_sheet_trade_alt",
                      "arbitration_walkaway", "coach_checkin",
                      "emergency_fill", "owner_meeting",
                      "fantasy_draft_pick",
                      # S2-2: in SUPPORTED_ACTIONS with handler bodies
                      # in season_goals/offseason_programs, but this
                      # gate never routed them -> unsupported reject,
                      # and screens mutated client-local instead.
                      "set_season_goal", "set_offseason_program"):
            # Phase 2: authoritative host execution of the full management
            # surface. Each handler validates every param against the
            # canonical Team objects and returns (True, summary) or
            # (False, reason); some return a (ok, detail, broadcast) triple
            # when the state didn't change (e.g. an offer that is merely
            # routed to another human needs no state broadcast).
            return self._apply_management_action(action, params, team,
                                                 manager)
        return False, f"unsupported action: {action}"

    def _apply_multiplayer_snapshot(self, save_bytes, label=""):
        """Replace local state with the host's snapshot (main thread).

        Native: Tk dashboard rebuild replaced by _ui_notify; the UI layer
        refreshes all views on "mp_state_synced".
        """
        # Lane B minimal hook: save_bytes are data-only PDSS now;
        # decode_save_bytes also accepts legacy restricted pickle.
        from save_load_system import decode_save_bytes
        try:
            data = decode_save_bytes(save_bytes)
        except Exception as e:
            print(f"Snapshot decode failed: {e}")
            self._mp_snapshot_failed(f"Could not decode the host's game "
                                     f"state ({e}). Make sure both sides run "
                                     f"the same build.")
            return
        try:
            self.save_manager._restore_game_state(data)
        except Exception as e:
            print(f"Snapshot restore failed: {e}")
            self._mp_snapshot_failed(f"Could not load the host's game "
                                     f"state ({e}). Make sure both sides run "
                                     f"the same build.")
            return
        try:
            _gm = getattr(self, "game_manager", None) or self
            self.league = _gm.league
            if hasattr(_gm, 'current_date'):
                self.current_date = _gm.current_date
            self._mp_spectator = False
            if self.mp_client is not None and getattr(self.mp_client, 'team_id', None):
                claimed = self._mp_find_team(self.mp_client.team_id)
                if claimed is not None:
                    _gm.user_team = claimed
                    self.user_team = claimed
            elif hasattr(_gm, 'user_team'):
                self.user_team = _gm.user_team
                if self.mp_client is not None:
                    self._mp_spectator = True
                    self._mp_toast(
                        "Spectating -- management actions are disabled.")
            try:
                self._update_team_colors()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if label:
                try:
                    self._rebuild_news_log_from_stories()
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            self._mp_toast(f"Synced: {label}")
        except Exception as e:
            print(f"Snapshot view refresh failed (non-fatal): {e}")
        self._ui_notify("mp_state_synced", label)

    def _handle_client_event(self, kind, payload):
        if kind == "state_sync":
            self._apply_multiplayer_snapshot(
                payload.get("save_bytes", b""), payload.get("label", ""))
        elif kind == "day_advanced":
            # New cycle: everyone votes again.
            self._mp_client_ready = False
            self._mp_refresh_continue_ui()
            self._mp_toast(f"Day advanced: {payload.get('game_date', '')}")
        elif kind == "advance_status":
            self._mp_refresh_continue_ui(payload)
        elif kind == "trade_offer":
            self._mp_show_trade_offer(payload)
        elif kind == "ntc_waiver_request":
            self._mp_answer_ntc_request(payload)
        elif kind == "draft_clock":
            self._mp_show_draft_clock(payload)
        elif kind == "fantasy_draft_clock":
            self._mp_show_fantasy_clock(payload)
        elif kind == "draft_update":
            self._mp_on_draft_update(payload)
        elif kind == "spectator_event":
            self._mp_on_spectator_event(payload)
        elif kind == "action_ack":
            self._mp_toast(f"Accepted: {payload.get('action', '')} "
                            f"({payload.get('result', '')})")
        elif kind == "action_rejected":
            self._mp_toast(f"Rejected: {payload.get('action', '')} -- "
                            f"{payload.get('reason', '')}")
        elif kind == "checkpoint":
            self._mp_toast(f"Host checkpoint: {payload.get('label', '')}")
        elif kind == "chat":
            self._mp_toast(f"{payload.get('from', '?')}: {payload.get('text', '')}")
        elif kind == "error":
            self._mp_toast(f"Host: {payload.get('message', '')}")
        elif kind == "disconnected":
            # Non-modal (screen-shift rule): no blocking question. A
            # dismissible card offers promotion; the last-synced state
            # stays browsable either way.
            try:
                self._mp_last_host_port = int(
                    getattr(self.mp_client, "port", 0) or 0)
            except Exception:
                self._mp_last_host_port = 0
            _reason = payload.get("reason", "")
            self.mp_client = None  # stops the poll loop
            try:
                self._mp_show_promote_card(_reason)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _handle_host_event(self, kind, payload):
        if kind == "action":
            # Never apply a client action while a snapshot worker is
            # serializing: defer until the "snapshot_done" event.
            if self.mp_host.snapshot_busy:
                self._mp_deferred_actions.append(payload)
                return
            res = self._apply_multiplayer_action(
                payload.get("action"), payload.get("params", {}),
                payload.get("manager", "?"))
            # Phase-2 handlers may return (ok, detail, broadcast): a routed
            # offer changes no state, so it needs no state broadcast.
            if isinstance(res, tuple) and len(res) == 3:
                ok, detail, broadcast = res
            else:
                ok, detail, broadcast = res[0], res[1], True
            try:
                self.mp_host.resolve_action(
                    payload.get("client_id"), payload.get("seq", 0),
                    bool(ok), str(detail),
                    broadcast=bool(broadcast))
            except Exception as e:
                print(f"resolve_action failed (non-fatal): {e}")
        elif kind == "snapshot_done":
            # Serialization finished: game objects are mutable again.
            # Replay any client actions that arrived mid-snapshot.
            deferred, self._mp_deferred_actions = \
                self._mp_deferred_actions, []
            for p in deferred:
                self._handle_host_event("action", p)
            # A ready gate that fired mid-snapshot gets its advance now.
            if getattr(self, '_mp_gate_pending', False):
                self._mp_gate_pending = False
                self._mp_evaluate_advance_gate("snapshot done")
        elif kind == "advance_changed":
            # A client readied/unreadied, claimed a team, or left: push the
            # fresh status and fire the advance if everyone is ready.
            self._mp_evaluate_advance_gate("readiness changed")
        elif kind == "trade_response":
            self._mp_resolve_trade_response(payload)
        elif kind == "ntc_waiver_answer":
            self._mp_resolve_ntc_answer(payload)
        elif kind == "team_claimed":
            team = self._mp_find_team(payload.get("team_id", ""))
            _gtok = str(payload.get("gm_token", "") or "")
            _gname = str(payload.get("name", "?") or "?")
            if team is not None:
                # A real person runs this club now: the AI must leave it
                # alone (parity with the local user's is_user_team).
                team.is_human_managed = True
                # GM persistence: stamp who runs this club. Saved with the
                # team so the seat survives host restarts -- the GM gets
                # their club back on rejoin.
                if _gtok:
                    try:
                        _lg = getattr(self, "league", None)
                        for _t in (getattr(_lg, "teams", None) or []):
                            if (_t is not team and
                                    getattr(_t, "mp_gm_token", "") == _gtok):
                                _t.mp_gm_token = ""
                                _t.mp_gm_name = ""
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    team.mp_gm_token = _gtok
                    team.mp_gm_name = _gname
            self._mp_toast(
                f"{payload.get('name', '?')} "
                f"claimed {payload.get('team_id', '')}")
        elif kind == "manager_left":
            team = self._mp_find_team(payload.get("team_id", ""))
            if team is not None:
                # Nobody's driving: back to AI control.
                team.is_human_managed = False
            # Drop any waiver/trade flows owned by the departed manager --
            # their one-transaction waivers die with the negotiation.
            _left_team = payload.get("team_id", "")
            if _left_team:
                for _wid in [w for w, p in
                             self._mp_pending_ntc.items()
                             if p.get("team_id") == _left_team]:
                    self._mp_pending_ntc.pop(_wid, None)
                for _oid in [o for o, p in
                             self._mp_pending_offers.items()
                             if p.get("proposer_team_id") == _left_team
                             or p.get("partner_team_id") == _left_team]:
                    _prop = self._mp_pending_offers.pop(_oid, None)
                    if _prop:
                        self._mp_clear_proposal_waivers(_prop)
            self._mp_toast(
                f"{payload.get('name', '?')} left "
                f"({payload.get('reason', '')})")
        elif kind == "manager_joined":
            self._mp_toast(f"{payload.get('name', '?')} joined")
        elif kind == "chat":
            self._mp_toast(f"{payload.get('from', '?')}: {payload.get('text', '')}")

    def _practice_day_key(self):
        _d = getattr(self, "current_date", None)
        return str(_d.isoformat() if hasattr(_d, "isoformat")
                   else (_d or ""))[:10]

    def _practice_gate(self, player):
        """One practice session per player per GAME day. The practice
        engine's history is per-instance (a fresh engine per call)
        and keyed to the wall clock, so light sessions could repeat
        all day (lane C S2). The stamp lives on the player, keyed to
        the game date. Returns (ok, reason)."""
        if str(getattr(player, "last_practice_game_date", "") or "") \
                == self._practice_day_key():
            return False, (f"{getattr(player, 'full_name', 'He')} has "
                           f"already practiced today.")
        return True, ""

    def _stamp_practice(self, player):
        try:
            player.last_practice_game_date = self._practice_day_key()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _rebuild_news_log_from_stories(self):
        """Rebuild the GUI news feed from the canonical news_stories list.

        news_stories is the save/snapshot copy every manager (including
        multiplayer clients) receives; the GUI news_log is the local view.
        """
        try:
            from datetime import date as _date
            stories = getattr(getattr(self, 'game_manager', None),
                              'news_stories', None) or []
            rebuilt = []
            for item in stories:
                if isinstance(item, dict):
                    d = item.get('date')
                    if isinstance(d, str):
                        try:
                            d = _date.fromisoformat(d)
                        except ValueError:
                            _log.debug("suppressed exception", exc_info=True)
                    rebuilt.append({'date': d, 'story': item.get('story', '')})
            self.news_log = rebuilt
        except Exception:
            _log.debug("suppressed exception", exc_info=True)


    def _apply_rivalry_action(self, action, params, team):
        """Apply a client's rivalry declaration/renounce to canonical state.

        The league's rivalry list syncs to every manager via STATE_SYNC, so a
        declared hate is immediately everyone's problem.
        """
        import reputation_system as rs
        import headlines as hl
        league = getattr(self, "league", None)
        if league is None:
            return False, "no league loaded"
        target_team = self._mp_find_team(str(params.get("target_team", "")))
        kind = str(params.get("target_kind", "team"))
        if kind not in ("team", "coach"):
            return False, "target_kind must be team or coach"
        try:
            if action == "declare_rivalry":
                rec, label = rs.declare_rivalry_for_gm(league, team,
                                                       target_team, kind)
                try:
                    hl.announce_rivalry_declaration(
                        self, getattr(team, "team_name", "?"),
                        getattr(target_team, "team_name", "?"), label, kind)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return True, (f"Rivalry declared vs {label} "
                              f"(heat {rec['intensity']:.0f})")
            ok = rs.renounce_rivalry_for_gm(league, team, target_team, kind)
            return (True, "Declaration renounced; the hate cools.") if ok else \
                (False, "no live declaration to renounce")
        except ValueError as e:
            return False, str(e)
        except Exception as e:
            return False, f"action failed: {e}"

    def get_settings(self):
        """Get current user settings or defaults (never builds a window)."""
        if not hasattr(self, 'user_settings'):
            # Load default settings if not already loaded. Reads
            # settings.json directly -- constructing a SettingsWindow here
            # used to flash a GUI and break headless/test use.
            try:
                load_settings = importlib.import_module("settings_store").load_settings  # pass6: Tk-free store (settings_window re-exports it)
                self.user_settings = load_settings()
            except Exception:
                # Fallback to basic defaults
                self.user_settings = {
                    'game_results': {
                        'show_user_team_only': True,
                        'default_leagues': ['National Hockey League'],
                        'max_games_display': '50',
                        'max_news_display': '10',
                        'default_news_categories': ['Team News', 'League News', 'Trades', 'Injuries']
                    }
                }
        return self.user_settings

    def _calculate_player_ratings(self, game_stats, events):
        """Calculate player ratings out of 10 based on game performance"""
        ratings = {}

        # Input-safe: sim engines may hand back None or a malformed shape;
        # a missing rating sheet must never abort result processing.
        if not isinstance(game_stats, dict):
            return ratings

        for team_name, team_stats in game_stats.items():
            if not isinstance(team_stats, dict):
                continue
            ratings[team_name] = {}
            for player_id, stats in team_stats.items():
                if not isinstance(stats, dict):
                    continue
                # Base rating starts at 5.0
                rating = 5.0
                
                # Goals are very valuable (+1.5 each)
                rating += stats.get('goals', 0) * 1.5
                
                # Assists are valuable (+1.0 each)
                rating += stats.get('assists', 0) * 1.0
                
                # Shots show offensive involvement (+0.1 each)
                rating += stats.get('shots', 0) * 0.1
                
                # Saves for goalies (+0.05 each)
                rating += stats.get('saves', 0) * 0.05
                
                # Time on ice shows involvement (+0.001 per second)
                rating += stats.get('toi', 0) * 0.001
                
                # Penalties hurt rating (-0.5 each)
                rating -= stats.get('penalties', 0) * 0.5
                
                # Cap rating between 1 and 10
                rating = max(1.0, min(10.0, rating))
                ratings[team_name][player_id] = round(rating, 1)
        
        return ratings

    def _snapshot_game_toi_fatigue(self, sim_engine, home_team, away_team):
        """Per-game TOI (seconds) + fatigue snapshots from the sim that ran
        the game, for the game-results player-stats tab.

        Integration read only: quick-sim stats ({team_name: {pid: {...}}}),
        GameSim's player_toi_seconds / player_fatigue / goaltender_fatigue
        ledgers (energy is 0-100 remaining, so fatigue = 100 - energy).
        Missing data stays missing -- the tab renders 'N/A' for it.
        """
        toi, fatigue = {}, {}
        sim = sim_engine
        # Quick-sim / AdvancedGameSim per-player stats
        try:
            stats = getattr(sim, 'stats', None) or {}
            for team in (home_team, away_team):
                pmap = stats.get(getattr(team, 'team_name', None), {}) or {}
                for pid, st in pmap.items():
                    if not isinstance(st, dict):
                        continue
                    if st.get('toi'):
                        toi[pid] = float(st.get('toi') or 0)
                    if st.get('fatigue'):
                        fatigue[pid] = float(st.get('fatigue') or 0)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # GameSim ledgers
        try:
            for pid, sec in (getattr(sim, 'player_toi_seconds', None)
                             or {}).items():
                if sec:
                    toi[pid] = float(sec)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            _pf = getattr(sim, 'player_fatigue', None) or {}
            _gf = getattr(sim, 'goaltender_fatigue', None) or {}
            for pid, energy in list(_pf.items()) + list(_gf.items()):
                fatigue[pid] = max(0.0, 100.0 - float(energy or 0))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Dressed goalies skate the whole game (mirrors the post-game wear
        # read): only fill in when the ledger has no entry.
        try:
            _gsec = float(getattr(sim, '_w3_game_seconds', 0.0) or 0.0)
            if _gsec > 0:
                for team in (home_team, away_team):
                    for p in getattr(team, 'roster', []) or []:
                        if getattr(p, 'primary_position', None) is PlayerPosition.GOALIE:
                            toi.setdefault(getattr(p, 'id', None), _gsec)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return toi, fatigue

    @staticmethod
    def _snapshot_team_lines(team):
        """Snapshot one club's even-strength line combos as player IDs.

        Thin wrapper over game_classes.snapshot_team_lines (the shared
        implementation also used by the box score Lines tab fallback).
        Never raises. (Muck 2026-10-02: post-game lines with combined
        ratings.)"""
        try:
            from game_classes import snapshot_team_lines as _snap
            return _snap(team)
        except Exception:
            return None

    def _snapshot_game_lines(self, home_team, away_team):
        """Stamp both clubs' line combos onto a game result. Never raises."""
        try:
            out = {}
            for team in (home_team, away_team):
                name = getattr(team, "team_name", None) or str(team)
                snap = self._snapshot_team_lines(team)
                if snap:
                    out[name] = snap
            return out
        except Exception:
            return {}

    def _generate_daily_emails(self):
        """Generate daily emails based on game events and random occurrences."""
        from game_classes import EmailGenerator
        import random
        
        # 1. Check for player injuries and generate injury reports (only for actual injuries)
        for player in self.user_team.roster + getattr(self.user_team, 'ahl_roster', []):
            if hasattr(player, 'is_injured') and player.is_injured:
                # Random chance to get injury update for actually injured players
                if random.random() < 0.3:  # 30% chance per day
                    # Use the player's ACTUAL injury data, not random flavor text
                    # (Muck 2026-10-02: fake injury reports were confusing)
                    try:
                        _itype = str(getattr(player, 'injury_type', '') or '').strip()
                        if not _itype or _itype.lower() in ('none', 'healthy', ''):
                            _itype = "Undisclosed injury"
                    except Exception:
                        _itype = "Undisclosed injury"
                    try:
                        _games = int(getattr(player, 'games_remaining_injured', 0) or 0)
                    except Exception:
                        _games = 0
                    if _games > 0:
                        _return = f"~{_games} games"
                    else:
                        _return = "Day-to-day"
                    injury_email = EmailGenerator.create_injury_report_email(
                        player.full_name,
                        _itype,
                        _return
                    )
                    self.send_email_to_user(injury_email)
        
        # 2. Scouting report completions (only for actual prospects in the system)
        available_prospects = getattr(self.user_team, 'prospects', []) + getattr(self.league, 'draft_prospects', [])
        if random.random() < 0.15 and available_prospects:  # 15% chance per day if prospects exist
            # Use actual scouts from team staff
            scouts = [staff for staff in getattr(self.user_team, 'staff', []) 
                     if 'scout' in staff.role.value.lower()]
            
            if scouts:
                scout = random.choice(scouts)
                prospect = random.choice(available_prospects)
                grades = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D"]
                
                scout_email = EmailGenerator.create_scouting_report_email(
                    scout.full_name,
                    prospect.full_name,
                    random.choice(grades)
                )
                self.send_email_to_user(scout_email)
        
        # 3. Contract negotiation updates (only for players with expiring contracts)
        if random.random() < 0.1:  # 10% chance per day
            # Find players with contracts expiring soon
            expiring_players = [p for p in self.user_team.roster 
                              if hasattr(p, 'contract') and p.contract and p.contract.years_remaining <= 1]
            
            if expiring_players:
                player = random.choice(expiring_players)
                agent_names = ["Mike Johnson", "Sarah Williams", "John Anderson", "Lisa Thompson"]
                
                # Generate realistic contract demands based on player rating
                if player.overall_rating() >= 85:
                    demand_range = "$8-12M per year"
                    years = "8 years"
                elif player.overall_rating() >= 78:
                    demand_range = "$5-8M per year" 
                    years = "6 years"
                elif player.overall_rating() >= 70:
                    demand_range = "$3-5M per year"
                    years = "4 years"
                else:
                    demand_range = "$1-3M per year"
                    years = "2-3 years"
                
                demand = f"My client {player.full_name} is seeking a {years} extension worth {demand_range}."
                
                contract_email = EmailGenerator.create_contract_negotiation_email(
                    player.full_name,
                    random.choice(agent_names),
                    demand
                )
                self.send_email_to_user(contract_email)
        
        # 4. Media requests (based on actual team performance)
        if random.random() < 0.08:  # 8% chance per day
            journalists = ["Sports Reporter", "Hockey Insider", "Beat Writer", f"{self.user_team.city} Times Reporter"]
            
            # Generate topics based on team situation
            topics = []
            
            # Add performance-based topics
            if hasattr(self.user_team, 'wins') and hasattr(self.user_team, 'losses'):
                if self.user_team.wins > self.user_team.losses:
                    topics.extend([
                        "the team's strong start to the season",
                        "what's been working well for the team",
                        "maintaining momentum going forward"
                    ])
                else:
                    topics.extend([
                        "how to turn the season around",
                        "addressing the team's recent struggles",
                        "changes being considered"
                    ])
            
            # Add general topics
            topics.extend([
                "upcoming roster decisions",
                "the development of young players", 
                "team chemistry and leadership",
                "expectations for the remainder of the season"
            ])
            
            media_email = EmailGenerator.create_media_request_email(
                random.choice(journalists),
                random.choice(topics)
            )
            self.send_email_to_user(media_email)
        
        # 5. League announcements (based on actual date and season context)
        if self.current_date.day == 1:  # First of every month
            month_name = self.current_date.strftime("%B")
            announcements = [
                (f"{month_name} League Update", f"League standings and statistical leaders for {month_name}."),
                ("Upcoming Schedule", f"Important games and events scheduled for {month_name}."),
                ("Player Safety Update", "Monthly reminder about player safety protocols and equipment checks.")
            ]
            
            subject, content = random.choice(announcements)
            league_email = EmailGenerator.create_league_announcement_email(subject, content)
            self.send_email_to_user(league_email)
        
        # 6. Trade deadline notifications (based on actual calendar)
        try:
            from trade_deadline_manager import trade_deadline_date as _tdd
            _dl = _tdd(getattr(self, "league", None),
                       deadline_year=self.current_date.year)
        except Exception:
            _dl = date(self.current_date.year, 3, 8)
        if _dl is not None:
            days_to_deadline = (_dl - self.current_date).days
            if 0 <= days_to_deadline <= 7 and random.random() < 0.5:
                deadline_email = EmailGenerator.create_league_announcement_email(
                    f"Trade Deadline Alert - {days_to_deadline} Days Remaining",
                    f"The NHL trade deadline is in {days_to_deadline} days. All trades must be completed by 3:00 PM EST on {_dl.strftime('%B %-d')}.\n\n"
                    f"Current roster size: {len(self.user_team.roster)} players\n"
                    f"Salary cap space: ${self.user_team.cap_space:,}"
                )
                deadline_email.is_urgent = True
                deadline_email.priority = 4
                self.send_email_to_user(deadline_email)

    def _generate_post_game_emails(self, game_result, opponent, result, user_score, opp_score, notable_events):
        """Generate emails after user team games based on actual game events."""
        from game_classes import EmailGenerator
        import random
        
        # 1. Post-game media summary (always after games)
        if random.random() < 0.7:  # 70% chance
            # Initialize summary with default value
            summary = f"Game ended {user_score}-{opp_score} against {opponent.team_name}"
            
            if result == "won":
                if user_score - opp_score >= 3:
                    summary = f"Dominant performance leads to {user_score}-{opp_score} victory over {opponent.team_name}"
                elif user_score > opp_score:
                    summary = f"Solid {user_score}-{opp_score} win against {opponent.team_name}"
            else:
                if opp_score - user_score >= 3:
                    summary = f"Team struggles in {opp_score}-{user_score} loss to {opponent.team_name}"
                else:
                    summary = f"Close {opp_score}-{user_score} loss to {opponent.team_name}"
            
            # Add notable events to summary
            goal_scorers = [event['player'].full_name for event in notable_events 
                          if event['event'] in ['Goal', 'Shootout Goal'] and 
                          event['player'] in self.user_team.roster]
            
            if goal_scorers:
                content = f"Game Summary:\n\n{summary}\n\n"
                content += f"Goal scorers: {', '.join(goal_scorers)}\n\n"
                content += f"The team will review game tape and prepare for the next matchup."
            else:
                content = f"Game Summary:\n\n{summary}\n\nThe team will analyze the performance and prepare for the next game."
            
            media_email = EmailGenerator.create_media_request_email(
                f"{self.user_team.city} Sports Reporter",
                content
            )
            media_email.subject = f"Post-Game: {self.user_team.team_name} vs {opponent.team_name}"
            self.send_email_to_user(media_email)
        
        # 2. Outstanding performance recognition
        for event in notable_events:
            if event['event'] == 'Hat Trick' and event['player'] in self.user_team.roster:
                recognition_email = EmailGenerator.create_league_announcement_email(
                    f"Hat Trick Recognition: {event['player'].full_name}",
                    f"Congratulations to {event['player'].full_name} on achieving a hat trick in tonight's game!\n\n"
                    f"This outstanding performance showcases the skill and dedication that makes hockey great.\n\n"
                    f"NHL Player Recognition Committee"
                )
                recognition_email.is_important = True
                self.send_email_to_user(recognition_email)
        
        # 3. Injury reports from game — only for ACTUAL injuries tracked by the
        # sim (Muck 2026-10-02: removed fake random injury reports that were
        # sent for healthy players without setting any injury fields).
        # Real injuries are reported via _generate_daily_emails above.

    def _grudge_week_grade(self, game_date, home_team, away_team,
                           home_score, away_score, went_to_ot, fights=0):
        """Post-game: call out hollow overhype when the game fizzled."""
        try:
            _mk = (home_team.team_name, away_team.team_name, str(game_date))
            _gm = getattr(self, "_grudge_marketed", None)
            if not (isinstance(_gm, set) and _mk in _gm):
                return
            _gm.discard(_mk)
            _margin = abs(home_score - away_score)
            if _margin >= 4 and not went_to_ot and fights == 0:
                self.add_news(
                    f"All that hype for this? "
                    f"{away_team.team_name} @ {home_team.team_name} "
                    f"fizzles {_margin} goals apart -- the fans feel sold "
                    f"a bill of goods.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    @staticmethod

    def _result_date_key(value):
        """Normalize a result's mixed-format date to a datetime.date."""
        try:
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, str):
                return datetime.strptime(value, '%Y-%m-%d').date()
            if isinstance(value, date):
                return value
        except (ValueError, AttributeError, TypeError):
            _log.debug("suppressed exception", exc_info=True)
        return None

    def is_trade_deadline_day(self):
        """Game-date check: is today trade deadline day (derived)?"""
        try:
            from trade_deadline_manager import get_deadline_manager
            return get_deadline_manager(self).is_deadline_day(
                self.current_date)
        except Exception:
            return False

    def _set_current_date(self, d):
        """Set the game date on the game manager.

        Moved from HockeyManagerGUI: the GUI version also synced
        game_manager.current_date, but inside GameManager we ARE the
        manager, so a single assignment suffices.
        """
        self.current_date = d
        try:
            if getattr(self, "league", None) is not None:
                self.league.current_date = d
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def update_inbox_notification(self):
        """Update the inbox button notification (UI shim: routes via _ui_notify)."""
        self._ui_notify('inbox_notification_updated')

    def _slate_deterministic_result(self, home_team, away_team, game_date):
        """Deterministic last-resort result (slate-guarantee tier 2).

        Compares average roster overall_rating with a small home-ice edge,
        rolls a seeded RNG (game date + team names -- reproducible), and
        produces a plausible scoreline: winner 2-5, loser 0..winner-1,
        occasional overtime (then a one-goal game). Team-symmetric apart
        from the home edge -- swapping the clubs swaps the outcome
        distribution. Writes no stats and touches no systems; the normal
        post-processing (standings etc.) treats it like any result. This
        is a FALLBACK, never a cheat path: every use is logged loudly via
        _log_slate_fallback and counted in _slate_fallbacks.
        """
        import random

        def _avg_overall(team):
            try:
                _rs = []
                for _p in (getattr(team, 'roster', None) or []):
                    try:
                        _rs.append(float(_p.overall_rating()))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                if _rs:
                    return sum(_rs) / len(_rs)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return 75.0  # neutral rating when the roster is unreadable

        _hn = getattr(home_team, 'team_name', None) or '?'
        _an = getattr(away_team, 'team_name', None) or '?'
        _home = _avg_overall(home_team) + 1.5  # small home-ice edge, rating pts
        _away = _avg_overall(away_team)
        _rng = random.Random(f"slate-guarantee|{game_date}|{_hn}|{_an}")
        # Logistic win probability on the rating gap; symmetric in the two
        # clubs apart from the home edge. ~8 rating points ~= 70/30.
        _p_home = 1.0 / (1.0 + 10.0 ** (-(_home - _away) / 8.0))
        _p_home = max(0.10, min(0.90, _p_home))
        _home_wins = _rng.random() < _p_home
        _wg = _rng.randint(2, 5)
        _ot = _rng.random() < 0.22
        _lg = _wg - 1 if _ot else _rng.randint(0, _wg - 1)
        if _home_wins:
            return home_team, away_team, (_wg, _lg), _ot, None
        return away_team, home_team, (_lg, _wg), _ot, None

    def _hold_draft_lottery(self, year):
        """Televised draft lottery (May 8). Real weighted odds, inbox card
        with a watch-the-reveal action, fan/room reactions for the user."""
        run_lottery = importlib.import_module("draft_lottery").run_lottery
        lottery_reveal_text = importlib.import_module("draft_lottery").lottery_reveal_text
        apply_user_reactions = importlib.import_module("draft_lottery").apply_user_reactions
        league = self.league
        league.initialize_all_draft_picks()
        rows = run_lottery(league, year)
        if not rows:
            return
        # Stash for the inbox "watch the reveal" action (the inbox reads it
        # off game_manager).
        _gm = getattr(self, "game_manager", None) or self
        _gm._pending_lottery_reveal = {
            "year": year, "rows": rows, "app": self,
        }
        summary = lottery_reveal_text(rows, year)
        try:
            from headlines import make_headline, deliver
            msg = make_headline("lottery_results", self.current_date, year=year,
                                summary=summary)
            if msg is not None:
                deliver(self, msg)
        except Exception:
            try:
                self.add_news(summary)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        apply_user_reactions(self, rows)
        # Ledger memory: the lottery is a league event worth remembering.
        try:
            from narrative_ledger import active_ledger
            led = active_ledger()
            if led is not None:
                winner = rows[0]["team"]
                _dup = any(e.get("kind") == "draft_lottery"
                           and e.get("facts", {}).get("year") == year
                           for e in led.events)
                if not _dup:
                    led.record(
                        "draft_lottery", teams=[winner], weight=40,
                        facts={"year": year, "winner": winner,
                               "second": rows[1]["team"] if len(rows) > 1 else ""},
                        text=(f"{winner} won the {year} draft lottery "
                              f"(#1 overall)."))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _hold_entry_draft(self, year):
        """Hold the annual entry draft"""
        print(f"🏒 ENTRY DRAFT {year} BEGINS! 🏒")
        
        # Generate draft prospects if they don't exist. The class is stamped
        # with its draft year: if last year's draft never ran (board never
        # opened), the stale class must NOT be reused for this year's draft.
        _prospect_year = getattr(self.league, 'draft_prospects_year', None)
        if not self.league.draft_prospects or _prospect_year != year:
            print("Generating draft prospects...")
            from draft_generator import generate_draft_class
            draft_quality = self.get_settings().get('simulation', {}).get('draft_class_quality', 'Normal')
            # Undrafted re-entry (real NHL rule): undrafted prospects are
            # automatically eligible again while still draft-eligible for
            # the new draft year (NA 18-20, Europeans 18-22 on Sept 15).
            # Aged-out undrafted players become free agents instead of
            # re-entering the draft pool.
            _undrafted = list(getattr(self.league, "undrafted_pool", None) or [])
            self.league.undrafted_pool = []
            if _undrafted:
                try:
                    from draft_generator import is_draft_eligible as _elig
                    _fa = getattr(self.league, "free_agents", None)
                    for _up in _undrafted:
                        try:
                            if _elig(getattr(_up, "birth_date", ""),
                                     getattr(_up, "nationality", ""), year):
                                _re = getattr(self.league, "draft_reentries",
                                              None)
                                if not isinstance(_re, list):
                                    _re = []
                                    self.league.draft_reentries = _re
                                if _up not in _re:
                                    _re.append(_up)
                                try:
                                    _up.draft_reentry = True
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                            else:
                                try:
                                    _up.team_name = "Free Agent"
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                                # Belt-and-suspenders: an aged-out player is a
                                # true free agent -- no stale rights stamps or
                                # re-entry flags may survive on him.
                                try:
                                    _up.rights_team = ""
                                    _up.rights_expiry_year = 0
                                    _up.rights_type = ""
                                    _up.camp_invite = False
                                    _up.draft_reentry = False
                                    _up.draft_reentry_from = ""
                                except Exception:
                                    _log.debug("suppressed exception", exc_info=True)
                                if isinstance(_fa, list) and \
                                        _up not in _fa:
                                    _fa.append(_up)
                        except Exception:
                            continue
                except Exception as _ure:
                    print(f"Undrafted re-entry processing failed: {_ure}")
            # draft_year / reentries params land with the draft_worker pass;
            # only pass what the installed signature accepts so un-patched
            # generators (and old saves) keep working.
            _gen_kwargs = {"num_prospects": 336, "quality": draft_quality}
            try:
                import inspect as _inspect
                _params = _inspect.signature(generate_draft_class).parameters
                if "draft_year" in _params:
                    _gen_kwargs["draft_year"] = year
                if "reentries" in _params:
                    _gen_kwargs["reentries"] = getattr(self.league, "draft_reentries", None)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self.league.draft_prospects = generate_draft_class(**_gen_kwargs)
            print(f"Generated {len(self.league.draft_prospects)} draft prospects")
            self.league.draft_prospects_year = year
            # Re-entries were folded into the class above; clear so they are
            # never double-added in a later draft.
            self.league.draft_reentries = []
            # Draft Story Engine: assign storylines to top prospects
            try:
                from draft_stories import assign_prospect_storylines, deliver_prospect_stories
                storylines = assign_prospect_storylines(self.league.draft_prospects)
                # Store on league for draft-day drama (projected ranks)
                self.league.prospect_storylines = storylines
                # Projected rank = index in the public consensus order
                # (draft_ranking), not current overall -- the projection is
                # about where the prospect is expected to GO.
                ranked = sorted(self.league.draft_prospects,
                                key=lambda p: getattr(p, 'draft_ranking', 0),
                                reverse=True)
                self.league.prospect_projected_rank = {
                    id(p): i + 1 for i, p in enumerate(ranked)
                }
                deliver_prospect_stories(self, storylines)
            except Exception as _dse:
                print(f"Draft storylines failed (non-fatal): {_dse}")
            # Part 3: headline storylines for the class -- posted as news
            # items ("title — text"), following the add_news pattern below.
            # Fully guarded: a missing news path never breaks the draft.
            try:
                from draft_stories import assign_headline_storylines as _ahsl
                for _story in (_ahsl(self.league.draft_prospects, year) or []):
                    try:
                        self.add_news(
                            "%s — %s" % (_story.get('title', 'Draft'),
                                         _story.get('text', '')))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            except Exception as _ahse:
                print(f"Draft headline storylines failed (non-fatal): {_ahse}")
        
        # Ensure draft picks are set up
        self.league.initialize_all_draft_picks()
        
        # Simulate draft lottery for first round
        self.league.simulate_draft_lottery(year)

        # Draft-day market: the lottery set the order, so every GM knows
        # where they're picking -- the phones light up like the trade
        # deadline. AI clubs trade up for need fits, and rebuilding clubs
        # shop veterans to contenders holding late firsts. (Never runs for
        # fantasy drafts: no trading there, by design.)
        try:
            run_draft_day_trading = importlib.import_module("draft_day_trades").run_draft_day_trading
            _ddt_deals = run_draft_day_trading(self.league, year, app=self)
            if _ddt_deals:
                self.add_news(
                    f"DRAFT BUZZ: {len(_ddt_deals)} draft-day deal(s) go down "
                    f"as GMs jockey for position.")
        except Exception as _dde:
            print(f"Draft-day trading failed (non-fatal): {_dde}")
        
        # Add news story about the draft
        draft_story = f"The {year} NHL Entry Draft begins today! Teams will select from a pool of {len(self.league.draft_prospects)} eligible prospects over 7 rounds."
        self.add_news(draft_story)
        # NOTE: no UI is opened here. The draft-day hub prompt (Draft Day
        # Central) follows immediately and its buttons open the draft board,
        # so draft day has a single entry point instead of two popups.

    def _calculate_season_awards(self, all_players):
        """Calculate award winners using the awards_race voting model.

        The same rankings the user sees in the Award Races tab decide the
        actual trophies -- no more display-vs-reality split. Each race
        mirrors real voting history (Hart: points + team success, Norris:
        modern offense-first D voting, Vezina: SV%/GAA/wins + GSAx, etc.).
        """
        awards = {}
        try:
            import awards_race as ar
        except ImportError:
            return awards

        players = [p for p in (all_players or []) if p is not None]
        teams = list(getattr(getattr(self, "league", None), "teams", []) or [])

        # Authoritative team strength map for Hart voting (from standings,
        # not player.team_name which may be stale).
        team_pct = {}
        for t in teams:
            gp = getattr(t, "games_played", 0) or 0
            pts = getattr(t, "points", 0) or 0
            team_pct[getattr(t, "team_name", "")] = (pts / (2 * gp)) if gp else 0.5
        # Authoritative player -> team map from roster membership. The
        # roster is the truth; player.team_name is just a label.
        roster_map = ar.roster_team_map(teams)

        def _info(entry):
            """Normalize a race entry to the {name, team, stats} contract."""
            if not entry:
                return None
            p = entry.get("player")
            if p is None:
                # Team-level award (Jennings, Adams)
                return {"name": entry.get("team") or entry.get("coach") or "?",
                        "team": entry.get("team", "?"),
                        "stats": ""} if entry else None
            name = getattr(p, "full_name", getattr(p, "name", "?"))
            try:
                _pid = int(getattr(p, "id", -1) or -1)
            except Exception:
                _pid = -1
            team = roster_map.get(_pid) or getattr(p, "team_name", "Unknown") or "Unknown"
            return {"name": name, "team": team, "stats": ""}

        def _top(race, award_name=None):
            try:
                r = race()
                top = r[0] if r else None
                # Rivalry lifecycle: a photo-finish award race gets
                # personal -- but only when at least one man has the
                # personality to take it personally (record_award_race
                # gates on base_controversy / fiery temperament).
                # Top two within 5% on the race's own score reads as a
                # genuinely contested vote. Runaways don't make enemies.
                # Additive: rivalries only.
                if award_name and r and len(r) >= 2:
                    try:
                        s1 = float(r[0].get("score", 0) or 0)
                        s2 = float(r[1].get("score", 0) or 0)
                        if s1 > 0 and (s1 - s2) / s1 < 0.05:
                            p1, p2 = r[0].get("player"), r[1].get("player")
                            if p1 is not None and p2 is not None \
                                    and p1 is not p2:
                                from reputation_system import \
                                    record_award_race as _rar
                                _rivs = getattr(
                                    getattr(self, "league", None),
                                    "rivalries", None)
                                if isinstance(_rivs, list):
                                    _rar(_rivs, p1, p2, award_name)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                return top
            except Exception:
                return None

        # Hart Trophy - MVP (points + team success)
        e = _top(lambda: ar.hart_race(players, team_pct,
                                   roster_map=roster_map), "Hart Trophy")
        info = _info(e)
        if info:
            info["stats"] = f"{e['points']} pts ({e['team_pct']:.3f} team)"
        awards["Hart Trophy (MVP)"] = info

        # Ted Lindsay - most outstanding player, voted by the players
        # (less team-success bias than the Hart)
        e = _top(lambda: ar.lindsay_race(players, team_pct,
                                      roster_map=roster_map),
                 "Ted Lindsay Award")
        info = _info(e)
        if info:
            info["stats"] = f"{e['points']} pts ({e['team_pct']:.3f} team)"
        awards["Ted Lindsay Award (Most Outstanding Player)"] = info

        # Art Ross - pure points
        e = _top(lambda: ar.art_ross_race(players), "Art Ross Trophy")
        info = _info(e)
        if info:
            p = e["player"]
            info["stats"] = (f"{getattr(p, 'goals', 0)}G "
                             f"{getattr(p, 'assists', 0)}A = {e['points']} pts")
        awards["Art Ross Trophy (Scoring Leader)"] = info

        # Rocket Richard - pure goals
        e = _top(lambda: ar.rocket_race(players), "Rocket Richard Trophy")
        info = _info(e)
        if info:
            info["stats"] = f"{e['goals']} goals"
        # Canonical: one identifier, one display label. The real trophy
        # is the Maurice "Rocket" Richard Trophy -- no duplicates.
        awards['Maurice "Rocket" Richard Trophy'] = info

        # Vezina - DECIDED BY GM VOTE (31 AI GMs + human ballot).
        # The race models the profile GMs look for, but the 5-3-1 tally
        # in league.vezina_votes is authoritative once the vote is held.
        e = _top(lambda: ar.vezina_race(players), "Vezina Trophy")
        info = _info(e)
        if info:
            p = e["player"]
            sv = getattr(p, "saves", 0) / max(1, getattr(p, "shots_against", 0) or 1)
            info["stats"] = f".{int(sv * 1000)} SV%, {getattr(p, 'wins', 0)}W"
        # Override with the voted winner when the vote has been held.
        try:
            _vv = getattr(getattr(self, "league", None), "vezina_votes",
                          None) or {}
            _syr = str(int(getattr(getattr(self, "league", None),
                                   "season_year", -1) or -1))
            _voted = _vv.get(_syr)
            if _voted and _voted.get("winner_id") not in (None, -1):
                _wid = int(_voted["winner_id"])
                for _pl in players:
                    try:
                        if int(getattr(_pl, "id", -2) or -2) == _wid:
                            info = _info({"player": _pl})
                            if info:
                                _sv = getattr(_pl, "saves", 0) / max(
                                    1, getattr(_pl, "shots_against", 0) or 1)
                                info["stats"] = (
                                    f".{int(_sv * 1000)} SV%, "
                                    f"{getattr(_pl, 'wins', 0)}W "
                                    f"(GM vote)")
                            break
                    except Exception:
                        continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        awards["Vezina Trophy (Best Goalie)"] = info

        # Norris - best defenseman (modern offense-first voting)
        e = _top(lambda: ar.norris_race(players), "Norris Trophy")
        info = _info(e)
        if info:
            info["stats"] = f"{e['points']} pts"
        awards["Norris Trophy (Best Defenseman)"] = info

        # Selke - best defensive forward
        e = _top(lambda: ar.selke_race(players), "Selke Trophy")
        info = _info(e)
        if info:
            info["stats"] = f"{e['score']:.1f} defensive score"
        awards["Selke Trophy (Defensive Forward)"] = info

        # Lady Byng - skill + sportsmanship (points discounted by PIM)
        e = _top(lambda: ar.byng_race(players), "Lady Byng Trophy")
        info = _info(e)
        if info:
            p = e["player"]
            info["stats"] = f"{e['points']} pts, {getattr(p, 'pim', 0)} PIM"
        awards["Lady Byng Trophy (Sportsmanship)"] = info

        # Calder - rookie of the year (NHL rookie eligibility)
        _syr = ar.calder_season_year(getattr(self, "current_date", None))
        e = _top(lambda: ar.calder_race(players, season_year=_syr), "Calder Trophy")
        info = _info(e)
        if info:
            info["stats"] = f"{e['points']} pts (rookie)"
        awards["Calder Trophy (Rookie of the Year)"] = info

        # Jennings - fewest team goals against
        e = _top(lambda: ar.jennings_race(teams))
        if e:
            awards["Jennings Trophy (Fewest GA)"] = {
                "name": e["team"], "team": e["team"],
                "stats": f"{e['goals_against']} GA"}
        else:
            awards["Jennings Trophy (Fewest GA)"] = None

        # Jack Adams - most overachieving coach
        e = _top(lambda: ar.adams_race(teams))
        if e:
            awards["Jack Adams (Best Coach)"] = {
                "name": e["coach"], "team": e["team"],
                "stats": f"+{e['score']:.3f} vs expectation"}
        else:
            awards["Jack Adams (Best Coach)"] = None

        return awards

    def _guarantee_offseason_tentpoles(self):
        """Run the draft lottery + entry draft when the calendar skipped them.

        The lottery (May 8) and entry draft (June 23-25) are date-triggered in
        _check_for_event_day, but _start_offseason jumps straight from the Cup
        to July 1 -- so in every path that completes the playoffs those dates
        are never simulated and the lottery + draft would be silently skipped
        (no prospects would ever enter the league). Run them here when the
        date-based path didn't; the per-year guards (lottery_held_years /
        draft_held_years) make this a no-op otherwise. Dates are set first so
        headlines, inbox cards and news land on the right day.
        """
        try:
            league = self.league
            # Season continuity (Muck 2026-10-02): draft_year derives from
            # GAME STATE, not date arithmetic. This method runs pre-rollover
            # (called from _start_offseason before league.end_of_season()),
            # so league.season_year is the just-completed season and its
            # entry draft is held in calendar year season_year + 1.
            # Manual date manipulation around the playoff gap can no longer
            # skip a season or mis-year the lottery/draft.
            draft_year = int(getattr(league, "season_year", 0) or 0) + 1
            # Sanity backstop: if the wall date disagrees with game state
            # by more than a year, the date was manipulated -- trust game
            # state and log the discrepancy loudly.
            try:
                _date_year = int(getattr(self.current_date, "year", 0) or 0)
                if _date_year and abs(_date_year - draft_year) > 1:
                    try:
                        self.add_news(
                            f"⚠️ Season continuity: wall date "
                            f"({self.current_date}) disagrees with league "
                            f"season {getattr(league, 'season_year', '?')} -- "
                            f"using game state for the {draft_year} draft.")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # 1. Lottery -- fully automatic, no user input needed.
            lotto_done = set(getattr(league, 'lottery_held_years', None) or [])
            if draft_year not in lotto_done:
                self._set_current_date(date(draft_year, 5, 8))
                try:
                    self._hold_draft_lottery(draft_year)
                except Exception:
                    debug_print("Tentpole lottery failed (non-fatal):")
                    import traceback
                    traceback.print_exc()
                else:
                    held = set(getattr(league, 'lottery_held_years', None) or [])
                    held.add(draft_year)
                    league.lottery_held_years = sorted(held)
            # 2. Entry draft -- setup (class, lottery order, news, storylines).
            # Skip entirely when the year's picks were already conducted
            # (interactive war room): regenerating the class would orphan
            # the drafted prospects and the conductor is idempotent anyway.
            draft_done = set(getattr(league, 'draft_held_years', None) or [])
            conducted = set(
                getattr(league, 'draft_conducted_years', None) or [])
            if draft_year not in draft_done and draft_year not in conducted:
                self._set_current_date(date(draft_year, 6, 24))
                try:
                    self._hold_entry_draft(draft_year)
                except Exception:
                    debug_print("Tentpole draft setup failed (non-fatal):")
                    import traceback
                    traceback.print_exc()
                else:
                    held = set(getattr(league, 'draft_held_years', None) or [])
                    held.add(draft_year)
                    league.draft_held_years = sorted(held)
                # 3. Conduct the picks. Headless auto-draft mirrors the draft
                # board's AI logic (ai_make_pick) for every club.
                # Design follow-up: interactive per-pick drafting via Draft Day
                # Central instead of auto-conducting the user's picks.
                try:
                    self._auto_conduct_entry_draft(draft_year)
                except Exception:
                    debug_print("Tentpole auto-draft failed (non-fatal):")
                    import traceback
                    traceback.print_exc()
        except Exception:
            debug_print("Offseason tentpole guarantee failed (non-fatal):")
            import traceback
            traceback.print_exc()

    def _career_matchday_pre(self):
        """Matchday morning: scout report to inbox + optional pre-match presser."""
        from game_classes import EmailMessage
        matchup = self._career_user_game_today()
        if not matchup:
            return
        home, away = matchup
        opponent = away if home == self.user_team else home
        # Scout report -> inbox (no popup)
        report = manager_career.generate_opposition_report(opponent, self.league.standings)
        lines = [f"SCOUT REPORT: {report['team']} (Danger: {report['danger_level']})",
                 f"Record: {report['record']}", "", "Strengths:"]
        lines += ["• " + s for s in report["strengths"]]
        lines.append("Weaknesses:")
        lines += ["• " + w for w in report["weaknesses"]]
        lines.append("Tactical advice:")
        lines += ["• " + a for a in report["tactical_advice"]]
        # Adaptive Rivals: has the opponent scouted your systems and
        # installed a hockey answer for tonight?
        try:
            from adaptive_rivals import adaptation_report_lines
            _adapt_lines = adaptation_report_lines(
                opponent, self.user_team, getattr(self, 'game_results', []))
            if _adapt_lines:
                lines.append("")
                lines.append("Their answer to your systems:")
                lines += ["• " + _l for _l in _adapt_lines]
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self.send_email_to_user(EmailMessage(
            sender="Chief Scout", sender_type="Scout",
            subject=f"Opposition report: {report['team']}",
            content="\n".join(lines), date_sent=self.current_date,
            category="Scouting"))
        # Pre-match presser now lives in the game-day inbox bundle
        # (delivered when Continue is pressed) -- no modal popup here.

    # ------------------------------------------------------------------
    # Game-day inbox bundle: pre-match presser + team talk + Watch Live /
    # Quick Sim choice delivered as ONE interactive inbox message instead
    # of the old modal chain (presser popup, game-mode popup, team-talk
    # popup). Post-match pressers arrive the same way. The gameplay
    # events themselves are unchanged -- only the delivery moved.
    # ------------------------------------------------------------------

    def _career_star_of_game(self, sim_engine, team) -> str:
        """Best performer name for the presser."""
        try:
            stats = getattr(sim_engine, "stats", {}) or {}
            team_stats = stats.get(team.team_name, {})
            best_id, best_g = None, -1
            for pid, st in team_stats.items():
                g = st.get("goals", 0) if isinstance(st, dict) else 0
                if g > best_g:
                    best_g, best_id = g, pid
            if best_id is not None:
                for p in (getattr(team, "roster", []) or []):
                    if p.id == best_id:
                        return f"{p.first_name} {p.last_name}"
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Fallback: captain or random skater
        for p in (getattr(team, "roster", []) or []):
            if getattr(p, "captaincy", None) == "C":
                return f"{p.first_name} {p.last_name}"
        return "your top line"
    
    def _career_team_games(self) -> int:
        b = self.career.board
        return b.season_wins + b.season_losses + b.season_otl

    def _career_team_strength(self, team) -> float:
        """Rough 0-100 squad strength for board expectations."""
        try:
            ratings = [manager_career._player_rating(p)
                       for p in (getattr(team, "roster", []) or [])]
            if not ratings:
                return 50.0
            return max(0.0, min(100.0, sum(ratings) / len(ratings) * 5.0))
        except Exception:
            return 50.0

    def _career_user_game_today(self):
        """Return (home_team, away_team) if the user plays today, else None."""
        team = self.user_team
        today = self.current_date
        for item in (self.league.schedule or []):
            try:
                if isinstance(item, dict):
                    d, h, a = item.get("date"), item.get("home_team"), item.get("away_team")
                elif isinstance(item, (tuple, list)) and len(item) >= 3:
                    d, h, a = item[0], item[1], item[2]
                else:
                    continue
                if d == today and (h == team or a == team):
                    return h, a
            except Exception:
                continue
        return None

    def _career_weekly_update(self):
        """Happiness/concerns, training morale & injury risk, assistant advice."""
        from game_classes import EmailMessage
        team = self.user_team
        team_games = self._career_team_games()
        noteworthy = []
        for p in (getattr(team, "roster", []) or []):
            try:
                noteworthy.extend(manager_career.update_player_happiness(p, team_games, team=team))
            except Exception:
                continue
        # Farm confidence: AHL production -> morale / attitude / call-up
        # buzz, once a week (ahl_system.weekly_farm_confidence). The morale
        # moves feed the existing call-up readiness "Confidence right now"
        # term and the happiness chain downstream; notes go to the inbox.
        try:
            import ahl_system
            _league = getattr(self.game_manager, "league", None)
            if _league is not None:
                for _note in ahl_system.weekly_farm_confidence(
                        _league, user_team=team):
                    try:
                        self.send_email_to_user(_note)
                    except Exception:
                        continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Fan sentiment (Wave C D34): slow weekly drift toward the
        # results baseline keeps the persistent fanbase mood honest
        # between the discrete presser/win nudges.
        try:
            from fan_sentiment import tick_fan_sentiment
            tick_fan_sentiment(team, current_date=self.current_date)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Bucket 5 (Muck 2026-10-02): fan-driven narratives fire on
        # sentiment tier changes / extreme tiers (with cooldown).
        try:
            from fan_narratives import maybe_fire_fan_narrative
            maybe_fire_fan_narrative(team, game_manager=self,
                                     current_date=self.current_date)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # L4 wire (Muck 2026-10-02): boardroom narratives -- the board
        # pressure nudge made visible ("Ownership losing patience...").
        # Same weekly cadence, own cooldown.
        try:
            from fan_narratives import maybe_fire_board_narrative
            maybe_fire_board_narrative(team, game_manager=self,
                                       current_date=self.current_date)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Training effects: morale + injury risk
        fx = self.career.training.weekly_effects()
        if fx["morale_delta"]:
            for p in (getattr(team, "roster", []) or []):
                m = getattr(p, "morale", 70) or 70
                p.morale = max(1, min(100, m + (5 if fx["morale_delta"] > 0 else -5)))
        import random as _r
        if _r.random() < 0.02 * fx["injury_risk_mult"]:
            candidates = [p for p in (getattr(team, "roster", []) or [])
                          if not getattr(p, "is_injured", False)]
            if candidates:
                # W3->W4 contract: the tired/worn player picks up the
                # training knock, not a uniform draw. Defensive: falls back
                # to the old uniform choice if condition_system is missing.
                try:
                    from condition_system import (
                        fatigue_injury_risk_mult as _w3_risk)
                    _weights = [max(0.2, float(_w3_risk(p)))
                                for p in candidates]
                    victim = _r.choices(candidates, weights=_weights, k=1)[0]
                except Exception:
                    victim = _r.choice(candidates)
                victim.is_injured = True
                victim.injury_type = "Training knock"
                victim.games_remaining_injured = _r.randint(1, 4)
                # Muck 2026-10-02: record to injury_history (was missing on this path)
                try:
                    _hist = getattr(victim, "injury_history", None)
                    if not isinstance(_hist, list):
                        _hist = []
                    _hist.append({"type": "Training knock", "region": "?",
                                 "games": victim.games_remaining_injured,
                                 "concussion": False})
                    victim.injury_history = _hist[-8:]
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                self.add_news(f"🤕 {victim.first_name} {victim.last_name} injured in training "
                              f"({victim.games_remaining_injured} games).")
        # Player concerns -> inbox (max 2 per week)
        concerns = manager_career.check_squad_concerns(team)[:2]
        for player, text in concerns:
            action_hint = ("Reply via Manager Hub → Squad tab to hold a private chat."
                           if not getattr(player, "transfer_requested", False)
                           else "Urgent: discuss his future in the Manager Hub → Squad tab.")
            self.send_email_to_user(EmailMessage(
                sender=f"{player.first_name} {player.last_name}",
                sender_type="Player",
                subject="Squad concern" + (" — TRANSFER REQUEST" if getattr(player, "transfer_requested", False) else ""),
                content=f"{text}\n\n{action_hint}",
                date_sent=self.current_date, category="Contracts",
                is_important=getattr(player, "transfer_requested", False),
                related_player_id=str(getattr(player, "id", ""))))
        for note in noteworthy[:3]:
            self.add_news(f"📋 {note}")
        # Occasional assistant coach advice
        if _r.random() < 0.25:
            advice = self._career_assistant_advice()
            if advice:
                self.send_email_to_user(EmailMessage(
                    sender="Assistant Coach", sender_type="Staff",
                    subject="Training & squad advice",
                    content=advice, date_sent=self.current_date,
                    category="General"))

    def _consume_team_talk_session(self, session_id):
        """Consume-once: remove a team-talk session after its answer applied."""
        try:
            sessions = getattr(self, "pending_sessions", None) or {}
            if session_id in sessions:
                del sessions[session_id]
            try:
                self.refresh_screen_navbar()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _create_awards_section(self, parent):
        """Create the awards section of the season summary."""
        # Get all players for award calculations
        all_players = []
        for team in self.league.teams:
            all_players.extend(team.roster)
        
        # Calculate award winners
        awards = self._calculate_season_awards(all_players)
        
        # Display awards in a grid
        ttk.Label(parent, text="NHL Award Winners", 
                 font=(self.FONT_FAMILY, 16, 'bold'), style='Title.TLabel').pack(pady=(10, 20))
        
        awards_grid = ttk.Frame(parent, style='Panel.TFrame')
        awards_grid.pack(fill='x', padx=20)
        
        row = 0
        for award_name, winner_info in awards.items():
            # Award name
            ttk.Label(awards_grid, text=f"{award_name}", 
                     font=(self.FONT_FAMILY, 11, 'bold'), 
                     style='Header.TLabel').grid(row=row, column=0, sticky='w', pady=5, padx=10)
            
            # Winner info
            if winner_info:
                winner_text = f"{winner_info['name']} ({winner_info['team']}) - {winner_info['stats']}"
            else:
                winner_text = "N/A"
            ttk.Label(awards_grid, text=winner_text, 
                     style='TLabel').grid(row=row, column=1, sticky='w', pady=5, padx=10)
            row += 1
            
    def _create_leaders_section(self, parent):
        """Create league leaders section."""
        ttk.Label(parent, text="League Statistical Leaders", 
                 font=(self.FONT_FAMILY, 16, 'bold'), style='Title.TLabel').pack(pady=(10, 20))
        
        # Get all players
        all_players = []
        for team in self.league.teams:
            all_players.extend(team.roster)
        
        skaters = [p for p in all_players if hasattr(p, 'stats') and p.primary_position.name != 'GOALIE']
        
        # Sort by points
        top_scorers = sorted(skaters, key=lambda p: getattr(p.stats, 'points', 0), reverse=True)[:10]
        
        # Create treeview
        columns = ('rank', 'name', 'team', 'gp', 'goals', 'assists', 'points')
        tree = ttk.Treeview(parent, columns=columns, show='headings', height=10)
        
        tree.heading('rank', text='#')
        tree.heading('name', text='Player')
        tree.heading('team', text='Team')
        tree.heading('gp', text='GP')
        tree.heading('goals', text='G')
        tree.heading('assists', text='A')
        tree.heading('points', text='P')
        
        tree.column('rank', width=40)
        tree.column('name', width=180)
        tree.column('team', width=80)
        tree.column('gp', width=50)
        tree.column('goals', width=50)
        tree.column('assists', width=50)
        tree.column('points', width=50)
        
        for i, player in enumerate(top_scorers, 1):
            tree.insert('', 'end', values=(
                i,
                player.full_name,
                getattr(player, 'team_name', 'UNK')[:3].upper(),
                getattr(player.stats, 'games_played', 0),
                getattr(player.stats, 'goals', 0),
                getattr(player.stats, 'assists', 0),
                getattr(player.stats, 'points', 0)
            ))
        
        tree.pack(fill='both', expand=True, padx=20, pady=10)
        
    def _create_team_summary_section(self, parent):
        """Create team summary section."""
        team = self.user_team
        team_stats = self.league.standings.get(team.team_name, {})
        
        ttk.Label(parent, text=f"Your Team: {team.team_name}", 
                 font=(self.FONT_FAMILY, 16, 'bold'), style='Title.TLabel').pack(pady=(10, 20))
        
        # Team record
        record_frame = ttk.Frame(parent, style='Panel.TFrame')
        record_frame.pack(fill='x', padx=20, pady=10)
        
        wins = team_stats.get('Wins', 0)
        losses = team_stats.get('Losses', 0)
        otl = team_stats.get('OTL', 0)
        points = team_stats.get('Points', 0)
        
        ttk.Label(record_frame, text=f"Record: {wins}-{losses}-{otl} ({points} pts)", 
                 font=(self.FONT_FAMILY, 14), style='Header.TLabel').pack(anchor='w')
        
        # Calculate league position
        sorted_standings = sorted(self.league.standings.items(), 
                                 key=lambda x: x[1].get('Points', 0), reverse=True)
        position = next((i+1 for i, (name, _) in enumerate(sorted_standings) if name == team.team_name), '?')
        
        ttk.Label(record_frame, text=f"League Position: {position} of {len(self.league.teams)}", 
                 font=(self.FONT_FAMILY, 12), style='TLabel').pack(anchor='w', pady=5)
        
        # Top team scorers
        ttk.Label(parent, text="Top Scorers", 
                 font=(self.FONT_FAMILY, 12, 'bold'), style='Header.TLabel').pack(pady=(20, 10), anchor='w', padx=20)
        
        team_players = sorted(team.roster, 
                             key=lambda p: getattr(p.stats, 'points', 0) if hasattr(p, 'stats') else 0, 
                             reverse=True)[:5]
        
        for player in team_players:
            stats = getattr(player, 'stats', None)
            if stats:
                pts = getattr(stats, 'points', 0)
                g = getattr(stats, 'goals', 0)
                a = getattr(stats, 'assists', 0)
                _tsl = ttk.Label(parent, text=f"  {player.full_name}: {g}G {a}A = {pts} pts", 
                         style='TLabel')
                _tsl.pack(anchor='w', padx=20)
                # EHM/FM24: right-click a scorer -> player menu.
                try:
                    bind_player_context = importlib.import_module("player_context_menu").bind_player_context
                    bind_player_context(_tsl, player, self)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
    
    def _deliver_intl_card(self, res):
        """Inbox card for a finished international tournament.
        Ported from main.py: the native GameManager called this but
        never defined it (AttributeError x4, playtest 2026-12-24)."""
        try:
            from headlines import make_headline, deliver
            from international import result_card_text
            msg = make_headline("international_results", self.current_date,
                                title=res.get("title", ""),
                                year=res.get("year", 0),
                                summary=result_card_text(res))
            if msg is not None:
                deliver(self, msg)
        except Exception:
            try:
                from international import result_card_text
                self.add_news(result_card_text(res))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _daily_international_window(self, today, year, league) -> None:
        """Fire the day's international window legs (Olympics announce /
        resolve, Worlds) with catch-up semantics: a skipped Feb 9, Feb 22
        or May 12 still fires late. Each leg is idempotent via
        league.intl_announced / league.intl_held, and medal day self-heals
        by announcing first when the prep is missing."""
        from international import (
            OLYMPIC_ANNOUNCE_MONTH, OLYMPIC_ANNOUNCE_DAY,
            OLYMPIC_MEDAL_MONTH, OLYMPIC_MEDAL_DAY,
            WORLDS_MONTH, WORLDS_DAY,
            is_olympic_year, announce_olympics, resolve_olympics,
            hold_worlds)
        _md = (today.month, today.day)
        _oly = is_olympic_year(year)
        _ann = (getattr(league, "intl_announced", None) or [])
        if (_md >= (OLYMPIC_ANNOUNCE_MONTH, OLYMPIC_ANNOUNCE_DAY)
                and _oly and year not in _ann):
            _story = announce_olympics(self, year)
            if _story:
                self.news_log.append({'date': self.current_date,
                                      'story': _story})
        if (_md >= (OLYMPIC_MEDAL_MONTH, OLYMPIC_MEDAL_DAY)
                and _oly):
            _held = (getattr(league, "intl_held", None) or {}).get(
                "olympics", [])
            if year not in _held:
                _res = resolve_olympics(self, year)
                if _res:
                    self._deliver_intl_card(_res)
        if _md >= (WORLDS_MONTH, WORLDS_DAY):
            _held = (getattr(league, "intl_held", None) or {}).get(
                "worlds", [])
            if year not in _held:
                _res = hold_worlds(self, year)
                if _res:
                    self._deliver_intl_card(_res)

        # Hub prompt: once per (event, year)
        try:
            event = get_todays_event(today)
        except Exception as e:
            debug_print(f"Event-day detection failed: {e}")
            return
        if not event:
            return
        prompted = [tuple(p) for p in (getattr(league, 'event_day_prompted', None) or [])]
        key = (event, year)
        if key in prompted:
            return
        prompted.append(key)
        league.event_day_prompted = [list(p) for p in prompted]
        # Defer the prompt so the daily sim UI finishes updating first
        self.after(500, lambda ev=event: self._prompt_event_day_safe(ev))

    def _get_developable_attributes(self, player):
        """Get list of attributes that can develop for a player"""
        from game_classes import PlayerPosition
        
        # Core attributes that all players can develop
        core_attrs = ['skating', 'checking', 'positioning', 'hockey_iq']
        
        # Position-specific developable attributes
        if hasattr(player, 'primary_position'):
            if player.primary_position == PlayerPosition.GOALIE:
                return core_attrs + ['goaltending', 'reflexes', 'rebound_control', 'composure']
            elif player.primary_position in [PlayerPosition.CENTER]:
                return core_attrs + ['passing', 'faceoffs', 'shooting', 'vision']
            elif player.primary_position in [PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING]:
                return core_attrs + ['shooting', 'shooting_accuracy', 'speed', 'puck_protection']
            else:  # Defense
                return core_attrs + ['blocking', 'stick_checking', 'strength', 'passing']
        
        return core_attrs

    def _league_sim_detail(self, league_key):
        """Return the configured sim detail for a league ('full' | 'quick' | 'scores').

        Set by the new-game setup wizard (gm.sim_detail). Defaults: the user's
        league runs full, everything else runs quick.

        NOTE (2026-09-29, BUG-025): sim_detail and user_league live on the
        GameManager (gm), not on the app. Reading them from self (the GUI)
        always missed, so every batch game silently ran 'quick'.
        """
        _gm = getattr(self, 'game_manager', None)
        detail = getattr(_gm, 'sim_detail', None) or {}
        if league_key in detail:
            return detail[league_key]
        user_league = getattr(_gm, 'user_league', None)
        if league_key and user_league and league_key == user_league:
            return 'full'
        return 'quick'

    def _offseason_board_review(self):
        """Year-end board reckoning + season rollover (BUG-011 fix).

        Gives BoardSystem.season_review() the first real caller it has
        ever had, then stashes the facts on the app for the season-review
        inbox card (season_review.py builds the full story: big moments,
        standouts, prospects, the four-corner season score).
        """
        career = getattr(self, 'career', None)
        board = getattr(career, 'board', None)
        if board is None or not hasattr(board, 'season_review'):
            return
        made, rounds, cup = self._user_playoff_result()
        headline, body, delta = board.season_review(made, rounds, cup)
        self._season_review_board = {
            "headline": headline, "body": body, "delta": delta,
            "made_playoffs": made, "playoff_rounds_won": rounds,
            "won_cup": cup,
            "expectation": getattr(board, 'expectation', None),
            "confidence": getattr(board, 'confidence', None),
            "season_number": getattr(board, 'season_number', None),
        }
        try:
            self.add_news(f"Board season review: {headline} "
                          f"(confidence {board.confidence}/100).")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # The season-review card: big moments, standouts/tough-go, story of
        # the year, prospect pipeline report, four-corner season score --
        # delivered to the inbox. Must run before league.end_of_season()
        # wipes the per-season stats it reads. Guarded: a card bug must
        # never break the season rollover.
        try:
            from season_review import deliver_season_review
            deliver_season_review(self)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _offseason_immortality(self):
        """Retirements, HOF vote, retired numbers, era arguments. One pass."""
        import immortality as _im
        league = getattr(self, "league", None)
        if league is None:
            return
        year = int(getattr(league, "season_year", 2026) or 2026)
        hist = getattr(self, "league_history", None)

        # 1. Hang them up.
        retired = _im.process_retirements(league, year)
        for snap in retired:
            try:
                if _im.career_score(snap) >= 60.0:
                    self.add_news(
                        f"{snap['name']} hangs them up: "
                        f"{snap['games']} games, {snap['points']} points"
                        f"{', ' + str(snap['wins']) + ' wins' if snap.get('goalie') else ''}. "
                        f"A career worthy of the Hall conversation.")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

        # 2. Raise the numbers.
        for snap in retired:
            try:
                if not _im.number_worthy(snap):
                    continue
                team = next(
                    (t for t in (getattr(league, "teams", None) or [])
                     if getattr(t, "team_name", "") == snap.get("team_name")),
                    None)
                if team is not None and _im.retire_number(team, snap, year):
                    try:
                        from headlines import deliver_spec as _deliver_spec
                        _deliver_spec(self, {
                            "kind": "special_event",
                            "event_kind": "jersey_retirement",
                            "text": f"{getattr(team, 'team_name', '')} will retire "
                                    f"{snap['name']}'s No. {snap['number']} -- "
                                    f"a pregame ceremony at the next home game.",
                            "home": getattr(team, 'team_name', ''),
                            "involved": (getattr(team, 'team_name', ''),),
                        })
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    self.add_news(
                        f"{getattr(team, 'team_name', '')} will retire "
                        f"{snap['name']}'s No. {snap['number']} -- "
                        f"a pregame ceremony at the next home game.")
            except Exception:
                continue

        # 3. The Hall calls (or doesn't).
        if hist is not None:
            report = _im.hof_ballot(league, hist, year)
            for ind in report.get("inducted", []):
                try:
                    _years = ind.get("ballot_years", 1)
                    _arc = (f" -- after {_years} years on the ballot, "
                            f"the wait is over" if _years > 1 else "")
                    self.add_news(
                        f"Hall of Fame: {ind['name']} is in "
                        f"({ind['votes']}/12 votes){_arc}.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            for bl in report.get("borderline", []):
                try:
                    self.add_news(
                        f"Hall of Fame debate: {bl['name']} falls short "
                        f"({bl['votes']}/12) -- the room is split between "
                        f"the compilers and the peak-value crowd. "
                        f"Back on the ballot next year.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

            # 4. Greatest team ever? Only when there's a real argument.
            arg = _im.era_argument(hist)
            if arg is not None:
                news = _im.era_argument_news(arg)
                if news:
                    self.add_news(news)

    def _present_team_talk_screen(self, sess, wake, epoch):
        """(Re-)present the team-talk screen for a Tier-B session.

        `wake` is the day-sim waiter to release on answer, or None when
        there is no live waiter (e.g. resumed after save/load -- the
        answer then parks in the session and the next Continue applies
        it pre-game, no re-ask). The view always rebuilds from the
        session's stored context: returning resumes the exact session.
        """
        TeamTalkView = importlib.import_module("manager_hub_window").TeamTalkView
        session_id = (sess or {}).get("id") if isinstance(sess, dict) else None
        tt = ((sess or {}).get("team_talk") or {}) if isinstance(sess, dict) else {}
        context = dict(tt.get("context") or {})
        if not context:
            context = {"situation": tt.get("situation", "even"),
                       "opponent_name": tt.get("opponent_name", "the opposition")}
        try:
            if self.user_team is not None:
                _team = self.user_team
            else:
                _team = None
        except Exception:
            _team = None
        # Revalidate the opponent against the live league (pattern:
        # revalidation on re-present). Falls back to the stored name.
        try:
            _opp = self._resolve_team_talk_opponent(tt)
            if _opp is not None:
                context["opponent_name"] = getattr(
                    _opp, "team_name",
                    context.get("opponent_name", "the opposition"))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        def _on_done(result):
            try:
                # View contract: (option, reaction, boost) tuple, or None
                # for "say nothing". Record the answer no matter what --
                # a malformed result still counts as answered (dismiss is
                # a separate path that never calls on_done).
                boost = 1.0
                if result:
                    try:
                        _opt, _reaction, boost = result
                    except (TypeError, ValueError):
                        try:
                            boost = float(result)
                        except (TypeError, ValueError):
                            boost = 1.0
                _gps = importlib.import_module("popup_system").get_pending_session
                s2 = _gps(self, session_id)
                if s2 is not None:
                    s2["dialogs"]["talk"] = {
                        "answered": True,
                        "boost": float(boost or 1.0),
                    }
                    t2 = s2.get("team_talk")
                    if isinstance(t2, dict):
                        t2["parked"] = False
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                self.refresh_screen_navbar()
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            if wake is not None:
                try:
                    # Don't wake a stale frame: if a load bumped the
                    # epoch after we presented, the waiter is already
                    # released and this answer belongs to the session.
                    if getattr(self, "_team_talk_epoch", 0) == epoch:
                        wake.set(True)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)

        try:
            view = self.show_screen("team_talk", "Pre-Match Team Talk",
                                    TeamTalkView, _team,
                                    "prematch", context,
                                    on_done=_on_done, fresh=True)
        except Exception:
            return None
        # Park-on-navigation: destroying the view WITHOUT an answer
        # parks the session (context preserved) and surfaces the resume
        # chip. The waiter is deliberately NOT released -- the day sim
        # stays paused on the talk. Dismiss = defer, never an answer.
        try:
            view.bind(
                "<Destroy>",
                lambda e, v=view, s=session_id:
                    self._on_team_talk_destroyed(e, v, s),
                add="+")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return view

    def _prune_team_talk_sessions(self, keep_date):
        """Drop team-talk sessions that can never resume (other dates)."""
        try:
            sessions = getattr(self, "pending_sessions", None) or {}
            for sid in list(sessions.keys()):
                try:
                    sess = sessions.get(sid)
                    if not isinstance(sess, dict) or sess.get("kind") != "team_talk":
                        continue
                    tt = sess.get("team_talk") or {}
                    if tt.get("date") != keep_date:
                        del sessions[sid]
                except Exception:
                    continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _record_season_to_history(self):
        """Record the completed season to League Memory.

        Called from _start_offseason after the champion is resolved but
        before league.end_of_season() wipes stats. Purely additive —
        records outcomes, never changes them.
        """
        from league_history import LeagueHistory
        # Get or create the history object on the career
        hist = getattr(self, 'league_history', None)
        if hist is None:
            hist = LeagueHistory()
            self.league_history = hist

        year = getattr(getattr(self, 'league', None), 'season_year', 2026)

        # Champion, runner-up, series score from the playoff bracket
        champion = None
        runner_up = None
        series_score = None
        try:
            pw = (getattr(self, 'open_windows', None) or {}).get('playoffs')
            bracket = None
            if pw is not None and hasattr(pw, 'winfo_exists') and pw.winfo_exists():
                _wb = getattr(pw, 'playoff_bracket', None)
                _lb = getattr(getattr(self, 'league', None),
                              'playoff_bracket', None)
                # BUG-REVIEW-002: ignore a stale decided bracket lingering
                # on the never-torn-down playoffs view; the league's bracket
                # is the live one (same identity invariant as above).
                bracket = _wb if (_wb is not None and _wb is _lb) else _lb
            if bracket is None:
                bracket = getattr(getattr(self, 'league', None), 'playoff_bracket', None)
            if bracket is not None:
                champ = getattr(bracket, 'stanley_cup_champion', None)
                champion = getattr(champ, 'team_name', None)
                # Final series for runner-up and score
                finals = (getattr(bracket, 'playoff_series', {}) or {}).get(
                    'stanley_cup_final', [])
                if finals:
                    s = finals[0]
                    winner = getattr(s, 'winner', None)
                    if winner is not None:
                        wname = getattr(winner, 'team_name', None)
                        # Runner-up is the other team
                        t1 = getattr(getattr(s, 'team1', None), 'team_name', None)
                        t2 = getattr(getattr(s, 'team2', None), 'team_name', None)
                        runner_up = t2 if wname == t1 else t1
                        ww = s.team1_wins if wname == t1 else s.team2_wins
                        lw = s.team2_wins if wname == t1 else s.team1_wins
                        series_score = f"{ww}-{lw}"
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Awards (calculate from current stats before wipe)
        awards = {}
        try:
            all_players = []
            for team in self.league.teams:
                if str(getattr(team, "league_name", "") or "") not in (
                        "", "National Hockey League"):
                    continue
                all_players.extend(team.roster)
            raw_awards = self._calculate_season_awards(all_players)
            # Normalize to {award_name: player_name}
            for award_name, winner in raw_awards.items():
                if winner is not None:
                    if isinstance(winner, dict):
                        awards[str(award_name)] = winner.get('name', '?')
                    else:
                        awards[str(award_name)] = getattr(
                            winner, 'full_name', getattr(winner, 'name', str(winner)))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Conn Smythe: decided at Cup-win time and stashed on the bracket
        # (playoff_system._decide_conn_smythe) -- the awards calculator only
        # covers the regular season, so inject it here for the history book.
        try:
            smythe_name = getattr(bracket, "conn_smythe_name", None)
            if smythe_name:
                awards["Conn Smythe"] = smythe_name
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Presidents' Trophy: best regular-season record
        presidents = None
        standings_snapshot = []
        try:
            best_pts = -1
            # NHL only (S2): league.teams includes 30 AHL shells --
            # history standings carried 62 rows, AHL clubs at 0 pts.
            _nhl_teams = [t for t in self.league.teams
                          if str(getattr(t, "league_name", "") or "")
                          in ("", "National Hockey League")]
            for team in _nhl_teams:
                st = self.league.standings.get(team.team_name, {})
                w = st.get('W', st.get('Wins', 0))
                l = st.get('L', st.get('Losses', 0))
                otl = st.get('OTL', 0)
                pts = w * 2 + otl
                if pts > best_pts:
                    best_pts = pts
                    presidents = team.team_name
                standings_snapshot.append({
                    "team": team.team_name,
                    "w": w, "l": l, "otl": otl, "pts": pts,
                })
            # Sort by points and keep ALL 32 clubs with their final rank --
            # history should remember a 29th-place finish, not just the
            # playoff field.
            standings_snapshot.sort(key=lambda x: x["pts"], reverse=True)
            for _rank, _row in enumerate(standings_snapshot, 1):
                _row["rank"] = _rank
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Conn Smythe: from awards if present, else None
        conn_smythe = awards.get("Conn Smythe")

        # League leaders: archive from live stats BEFORE league.end_of_season()
        # wipes them. Without this, season-end reports read zeros (BOT-005).
        leaders = {}
        try:
            # Reg-season only (S2): stats is playoff-inclusive at
            # record time (event engine folds playoff games into
            # stats + playoff_stats); subtract the playoff ledger.
            # NHL clubs only, same AHL-shell filter as standings.
            def _reg(_p, _name):
                _v = getattr(getattr(_p, "stats", None), _name, 0) or 0
                _pv = getattr(getattr(_p, "playoff_stats", None),
                              _name, 0) or 0
                return max(0, _v - _pv)
            _skaters, _goalies = [], []
            for _team in (getattr(getattr(self, "league", None), "teams", None) or []):
                if str(getattr(_team, "league_name", "") or "") not in (
                        "", "National Hockey League"):
                    continue
                for _p in (getattr(_team, "roster", None) or []):
                    _pos = str(getattr(getattr(_p, "primary_position", None), "name", ""))
                    if getattr(_p, "stats", None) is None:
                        continue
                    _row = {"GP": _reg(_p, "games_played"),
                            "G": _reg(_p, "goals"),
                            "A": _reg(_p, "assists"),
                            "saves": _reg(_p, "saves"),
                            "sa": _reg(_p, "shots_against"),
                            "ga": _reg(_p, "goals_against"),
                            "W": _reg(_p, "wins"),
                            "SO": _reg(_p, "shutouts")}
                    _row["PTS"] = _row["G"] + _row["A"]
                    _row["SV%"] = (_row["saves"] / _row["sa"]
                                   if _row["sa"] else 0.0)
                    _row["GAA"] = (_row["ga"] / _row["GP"]
                                   if _row["GP"] else 0.0)
                    if "GOALIE" in _pos.upper():
                        _goalies.append((_p, _row, getattr(_team, "team_name", "?")))
                    else:
                        _skaters.append((_p, _row, getattr(_team, "team_name", "?")))
            _by_pts = sorted(_skaters, key=lambda ps: ps[1]["PTS"],
                             reverse=True)[:10]
            leaders["top_scorers"] = [
                {"name": getattr(_p, "full_name", "?"), "team": _tm,
                 "GP": _s["GP"], "G": _s["G"], "A": _s["A"],
                 "PTS": _s["PTS"]}
                for _p, _s, _tm in _by_pts]
            _by_g = sorted(_skaters, key=lambda ps: ps[1]["G"],
                           reverse=True)[:10]
            leaders["top_goal_scorers"] = [
                {"name": getattr(_p, "full_name", "?"), "team": _tm,
                 "G": _s["G"]}
                for _p, _s, _tm in _by_g]
            _q_goalies = [_g for _g in _goalies if _g[1]["GP"] >= 10]
            _by_sv = sorted(_q_goalies, key=lambda ps: ps[1]["SV%"],
                            reverse=True)[:5]
            leaders["top_goalies"] = [
                {"name": getattr(_p, "full_name", "?"), "team": _tm,
                 "GP": _s["GP"], "SV%": round(_s["SV%"], 3),
                 "GAA": round(_s["GAA"], 2), "W": _s["W"],
                 "SO": _s["SO"]}
                for _p, _s, _tm in _by_sv]
            _total_g = sum(_s["G"] for _, _s, _ in _skaters)
            _total_gp = sum(_s["GP"] for _, _s, _ in _skaters)
            if _total_gp:
                leaders["goals_per_game"] = round(
                    _total_g / (_total_gp / 18), 2)
            # Shot-weighted league SV% (was unweighted >=10GP mean,
            # biased high by part-timers -- S2).
            _sv_tot = sum(_s["saves"] for _, _s, _ in _goalies)
            _sa_tot = sum(_s["sa"] for _, _s, _ in _goalies)
            if _sa_tot:
                leaders["avg_save_pct"] = round(_sv_tot / _sa_tot, 3)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        hist.record_season(
            year=year,
            champion=champion,
            runner_up=runner_up,
            series_score=series_score,
            presidents_trophy=presidents,
            conn_smythe=conn_smythe,
            awards=awards,
            standings_snapshot=standings_snapshot,
            leaders=leaders,
        )

        # History engine (records/landmarks/awards/milestones): was
        # only rebuilt on save LOAD, so a fresh career's book stayed
        # empty until a reload. Record now, pre-wipe, idempotently.
        # Revolutionary season rollover (league-memory decay, cap era)
        # likewise had no production caller.
        try:
            import history_engine as _he2
            _lg2 = getattr(self, 'league', None)
            if _lg2 is not None:
                _hist2 = _he2.ensure_history(_lg2)
                _he2.rebuild_from_league(_hist2, _lg2, hist, season=year)
        except Exception as _hee:
            print(f"history engine record failed: {_hee}")
        try:
            import revolutionary_systems as _rev2
            _rev2.advance_season(getattr(self, 'league', None), year + 1)
        except Exception as _rve:
            print(f"revolutionary advance_season failed: {_rve}")
        # Franchise records: fold each team's season into the record book.
        # Runs before end_of_season() wipes per-season stats.
        try:
            season_label = f"{year}-{str(year + 1)[-2:]}"
            for team in self.league.teams:
                hist.franchise_records.update_from_season(team, season_label)
                try:
                    _streak = int(getattr(team, "longest_win_streak", 0) or 0)
                    if _streak >= 3:
                        hist.franchise_records.record_streak(
                            team.team_name, "win", _streak, season_label)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _simulate_game_full_batch(self, home_team, away_team):
        """Full event-by-event sim for batch games in 'full'-detail leagues.

        Uses simulation.GameSim (the hooked engine). Player season stats —
        goals, assists, and games played — are updated by the engine itself.
        Returns (winner, loser, scores, went_to_ot, sim).
        """
        from simulation import GameSim
        from arena_atmosphere import crowd_hype_for_tension
        _atm = _pregame_atmosphere(
            home_team, away_team,
            league=getattr(self, "league", None),
            milestone_home=home_team.team_name in
            getattr(self, "_milestone_watch_teams", set()),
            ceremony=bool(getattr(home_team, "_pending_ceremony", None)))
        sim = GameSim(home_team, away_team, atmosphere=_atm,
                      crowd_hype=crowd_hype_for_tension(
                          _atm.get("energy", 50.0), _atm.get("mood", 30.0)))
        # Perf (2026-10-07): batch sims don't need position snapshots.
        # _emit_skate runs ~2800x/game doing 77k round() calls for the
        # _sniff listener below, which ignores skate data entirely.
        sim._suppress_skate = True
        # Deployment directive: feed today's trade-deadline stances to the
        # ice-time ecosystem so coaches read team direction (buyer/seller).
        # Additive; the stance model lives in trade_storylines.
        try:
            from deployment_policy import set_team_direction as _set_tdir
            import trade_storylines as _ts
            _set_tdir({home_team.team_name: _ts.stance(self, home_team.team_name),
                       away_team.team_name: _ts.stance(self, away_team.team_name)})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        periods = set()
        had_shootout = {'v': False}

        def _sniff(ev):
            if isinstance(ev, dict):
                periods.add(ev.get('period', 1))
                if ev.get('type') == 'shootout_end':
                    had_shootout['v'] = True

        sim.pbp_listeners.append(_sniff)
        # Pregame ceremony (if one is queued).
        try:
            import immortality as _im3
            _im3.consume_ceremony(self, home_team, sim)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        winner, loser, scores, _game_log, _notable = sim.run()
        went_to_ot = any(p > 3 for p in periods)
        return winner, loser, scores, went_to_ot, sim

    def _calculate_team_strength(self, team):
        """Quick team strength calculation for lightweight simulation"""
        # Use cached calculation if available
        cache_key = f"strength_{team.team_name}"
        if hasattr(self, '_strength_cache') and cache_key in self._strength_cache:
            return self._strength_cache[cache_key]
        
        if not hasattr(self, '_strength_cache'):
            self._strength_cache = {}
        
        # Enhanced strength calculation based on key players
        total_strength = 0
        player_count = 0

        # Injured or suspended players don't dress: use available skaters
        # (fall back to full roster if the team is decimated)
        skaters = [p for p in team.roster
                   if not getattr(p, 'is_injured', False)
                   and not (getattr(p, 'suspension_games_remaining', 0)
                            or 0)]
        if len(skaters) < 14:
            skaters = list(team.roster)

        # Sample top players for speed, but weight by position importance
        sorted_roster = sorted(skaters, key=lambda p: p.overall_rating(), reverse=True)
        top_forwards = [p for p in sorted_roster if p.primary_position.name in ['LEFT_WING', 'RIGHT_WING', 'CENTER']][:9]
        top_defense = [p for p in sorted_roster if p.primary_position.name in ['LEFT_DEFENSE', 'RIGHT_DEFENSE']][:6]  
        top_goalies = [p for p in sorted_roster if p.primary_position.name == 'GOALIE'][:2]
        
        # Weight positions appropriately
        for player in top_forwards:
            total_strength += player.overall_rating() * 0.6  # Forwards are 60% of team strength
            player_count += 0.6
            
        for player in top_defense:
            total_strength += player.overall_rating() * 0.3  # Defense is 30% of team strength  
            player_count += 0.3
            
        for player in top_goalies:
            total_strength += player.overall_rating() * 0.1  # Goalies are 10% of team strength
            player_count += 0.1
        
        # Normalize to 0.5-1.0 range for goal calculation.
        # (native 1-100 scale: 70 avg -> 0.5, 80 avg -> 0.75, 90 avg -> 1.0;
        #  typical NHL clubs sit ~78-85. Re-anchored 2026-09-29 for parity
        #  with the event sim: the old 50-point anchors (35/30) saturated
        #  every NHL roster at 1.0, killing team-quality differentiation.)
        avg_ovr = (total_strength / max(player_count, 1)) if player_count > 0 else 80.0
        strength = 0.5 + (avg_ovr - 70) / 40.0
        strength = max(0.5, min(1.0, strength))  # Clamp between 50-100% strength
        
        # Cache the result
        self._strength_cache[cache_key] = strength
        
        return strength
    def _calculate_star_player_effects(self, team, situation_score=None):
        """Calculate individual star player effects on game outcome"""
        effects = {
            'offensive_boost': 0.0,
            'defensive_reduction': 0.0,
            'clutch_factor': 0.0
        }
        
        # Get top players by position -- only dressed players move the
        # needle. Suspended or injured stars don't boost the team from
        # the press box (same exclusion the strength calc uses).
        available = [p for p in team.roster
                     if not getattr(p, 'is_injured', False)
                     and not (getattr(p, 'suspension_games_remaining', 0)
                              or 0)]
        sorted_roster = sorted(available, key=lambda p: p.overall_rating(), reverse=True)
        top_forwards = [p for p in sorted_roster if p.primary_position.name in ['LEFT_WING', 'RIGHT_WING', 'CENTER']][:3]
        top_defense = [p for p in sorted_roster if p.primary_position.name in ['LEFT_DEFENSE', 'RIGHT_DEFENSE']][:2]
        top_goalies = [p for p in sorted_roster if p.primary_position.name == 'GOALIE'][:1]
        
        # Elite forwards boost offensive production
        # D28 (Wave A, 2026-10-01, Muck): retiered to the true 1-100
        # talent bands. The old thresholds (52/50/47/44) handed nearly
        # every rostered forward the max effect -- a flat +0.4 for all 32
        # teams, the opposite of a hierarchy. Now aligned with the talent
        # tiers (RE-ANCHOR 2026-12-24 post-deflation, -4 skaters /
        # -3 goalies): Generational 88+ -> 0.25, Elite 84+ -> 0.18,
        # Very good 80+ -> 0.10, Good 76+ -> 0.05.
        for forward in top_forwards:
            rating = forward.overall_rating()
            if rating >= 88:  # Generational (RE-ANCHOR -4)
                effects['offensive_boost'] += 0.25
            elif rating >= 84:  # Elite (RE-ANCHOR -4)
                effects['offensive_boost'] += 0.18
            elif rating >= 80:  # Very good (RE-ANCHOR -4)
                effects['offensive_boost'] += 0.10
            elif rating >= 76:  # Good (RE-ANCHOR -4)
                effects['offensive_boost'] += 0.05
        
        # Elite defensemen reduce opponent scoring
        # (native 1-100 scale: ~84+ is a top-pair NHL defender)
        # (clutch moved to team_clutch.py -- shared dynamic factor)
        for defenseman in top_defense:
            rating = defenseman.overall_rating()
            if rating >= 89:  # Elite defender (Norris level, RE-ANCHOR -4)
                effects['defensive_reduction'] += 0.25
            elif rating >= 86:  # Very good defender (RE-ANCHOR -4)
                effects['defensive_reduction'] += 0.15
            elif rating >= 83:  # Good defender (RE-ANCHOR -4)
                effects['defensive_reduction'] += 0.08
            elif rating >= 80:  # Decent defender (RE-ANCHOR -4)
                effects['defensive_reduction'] += 0.03
        
        # Elite goalies have major defensive impact
        # (native 1-100 scale: ~79+ is an NHL starter; 88+ is Vezina-tier)
        # Factor-calibrated 2026-09-29 vs the event sim: the event engine's
        # goalie response is ~2x the old tiers (weak goalie 86->30: +0.37
        # there vs +0.13 here; elite 87->95: -0.30 there vs -0.20 here).
        # Steepened through the NHL range and extended below it -- a bad
        # goalie actively bleeds goals (negative reduction), matching the
        # event sim's continuous (unfloored) goalie skill response.
        for goalie in top_goalies:
            rating = goalie.overall_rating()
            if rating >= 92:  # Generational goalie (RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.60
            elif rating >= 88:  # Elite goalie (Vezina level, RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.48
            elif rating >= 85:  # Very good goalie (RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.36
            elif rating >= 82:  # Good goalie (RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.25
            elif rating >= 79:  # Decent goalie (RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.16
            elif rating >= 76:  # Fringe starter (RE-ANCHOR -3)
                effects['defensive_reduction'] += 0.08
            else:  # Continuous below fringe: weak goalie bleeds goals
                # Slope 0.029->0.017, floor -1.40->-0.85 (2026-12-24 P0
                # lane): weak-goalie cell (starter 85->29 ovr) moved
                # lightweight d_home +1.590 (n=1024, SE .044) vs
                # production GameSim +0.807 (n=192, SE .191) and legacy
                # AdvGS +1.393 (n=384) -- quick mode bled ~2x the full
                # engine. New swing ~1.0 goal. Tiers >=79 untouched
                # (elite cell already matched), season impact ~-0.01 GPG.
                effects['defensive_reduction'] += max(-0.85, 0.08-(76-rating)*0.017)
        
        # Cap the effects to prevent unrealistic swings
        effects['offensive_boost'] = min(0.4, effects['offensive_boost'])
        effects['defensive_reduction'] = max(-0.85, min(0.7, effects['defensive_reduction']))
        # Clutch: dynamic per-team factor (team_clutch.py), shared with the
        # advanced engine so factor parity holds by construction. Replaces
        # the old saturated accumulation (forward tiers were on the wrong
        # rating scale -- 1.00 for every club).
        try:
            from team_clutch import team_clutch_factor
            effects['clutch_factor'] = team_clutch_factor(
                team, league=getattr(self, 'league', None),
                situation_score=situation_score)
        except Exception:
            effects['clutch_factor'] = 1.0
        
        return effects

    def _career_morale_modifier(self, team) -> float:
        """FM-style squad-confidence modifier from average morale.

        Native 1-100 morale: 70 is neutral, each point moves expectations
        0.03% -- factor-calibrated 2026-09-29 vs the event sim, whose
        per-shot morale channel moves a fully toxic room only ~-1.3%
        (the old 0.1%/pt, +/-3% intent, overstated it ~2.5x). Own channel
        next to the situations factor: situations reads room structure,
        bench buy-in and hunger counts; this reads the squad's raw
        confidence level. Applied only in the lightweight quick-sim.
        """
        try:
            roster = getattr(team, "roster", []) or []
            if not roster:
                return 1.0
            avg = sum((getattr(p, "morale", 70) or 70) for p in roster) / len(roster)
            return max(0.97, min(1.03, 1.0 + (avg - 70) * 0.0003))
        except Exception:
            return 1.0

    def _generate_player_stats(self, home_team, away_team, home_goals,
                               away_goals, ot_winner_name=None):
        """DEPRECATED (2026-12-29): allocated stat generation, retained
        only for legacy callers.  Production bulk runs bulk_event_model
        via _simulate_game_lightweight; do not add new callers.

        Generate realistic individual player statistics from team game results.
        
        Ensures statistical coherence:
        - Team shots = sum of skater shots = opposing goalie shots_against
        - Hat tricks properly detected (3+ goals in one game)
        - Only dressed players (18 skaters + 1 goalie) get GP
        """
        import random
        
        # Track team shot totals for reconciliation
        team_shots = {}
        self._lw_toi_accum = {}
        # Power-play/team stats via the shared helper (PP/PK mirror,
        # goals_by_period, stash for the batch recorder).
        _pp = self._lightweight_team_stats(
            home_team, away_team, home_goals, away_goals,
            ot_winner_name=ot_winner_name)
        _scorers = {}
        _assisters = {}
        _dressed_by_team = {}
        
        for team, team_goals, opp_goals in [(home_team, home_goals, away_goals), (away_team, away_goals, home_goals)]:
            # Dressed lineup: 12 forwards, 6 defensemen, 1 goalie (NHL standard: 18 skaters)
            # Injured or suspended players don't dress
            healthy = [p for p in team.roster
                       if not getattr(p, 'is_injured', False)
                       and not (getattr(p, 'suspension_games_remaining', 0)
                                or 0)]
            # Dress the BEST healthy 12F/6D (roster order is not a
            # lineup; DEFENSE-position players were excluded entirely).
            _by_ovr = lambda p: p.overall_rating()
            forwards = sorted(
                [p for p in healthy if p.primary_position.name in
                 ['LEFT_WING', 'RIGHT_WING', 'CENTER']],
                key=_by_ovr, reverse=True)[:12]
            defensemen = sorted(
                [p for p in healthy if p.primary_position.name in
                 ['LEFT_DEFENSE', 'RIGHT_DEFENSE', 'DEFENSE']],
                key=_by_ovr, reverse=True)[:6]
            dressed_skaters = forwards + defensemen  # 18 skaters
            _dressed_by_team[team.team_name] = dressed_skaters
            
            # Track per-player game goals for hat trick detection
            game_goals = {p.id: 0 for p in dressed_skaters}
            
            # Distribute goals and assists
            # Shootout winner's goal is not a skater goal (NHL rule).
            goals_to_distribute = team_goals - (
                1 if _pp[team.team_name].get('shootout_win') else 0)
            # P1 (scoring calibration 2026-09-29): NHL-shaped assists per
            # goal -- 68% two, 30% one, 2% unassisted (A/G ~1.66). The
            # assister selection below stays ovr-weighted and unchanged.
            
            # Star-concentrated weights (scoring_balance): goals lean
            # shooting, assists lean passing, both exponential in
            # talent so top lines take an NHL-shaped share.
            from scoring_balance import star_scoring_weight as _ssw
            def _weights(kind):
                out = []
                for player in dressed_skaters:
                    _fwd = player.primary_position.name in (
                        'LEFT_WING', 'RIGHT_WING', 'CENTER')
                    _w = _ssw(
                        player.overall_rating(),
                        shooting=getattr(player, 'shooting', 50),
                        passing=getattr(player, 'passing', 50),
                        offensive_awareness=getattr(
                            player, 'offensive_awareness', 50),
                        is_forward=_fwd, kind=kind)
                    # Archetype share: snipers take the shots/goals,
                    # playmakers take the assists (distribution only,
                    # team totals untouched).
                    try:
                        from player_archetypes import get_tendency as _gt_lw
                        _w *= (_gt_lw(player, "shoot") ** 0.6
                               if kind == "goal"
                               else _gt_lw(player, "pass") ** 0.8)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    out.append(_w)
                return out
            _goal_weights = _weights("goal")
            _assist_weights = _weights("assist")
            _gw = {pl.id: w for pl, w in zip(dressed_skaters,
                                             _goal_weights)}
            _aw = {pl.id: w for pl, w in zip(dressed_skaters,
                                             _assist_weights)}
            # Beta11 laneB Art Ross mechanism: deployment co-presence.
            # The old draw took scorer and assisters independently
            # from all 18 dressed skaters, so the star collected
            # assists on 4th-line goals he was never on the ice for
            # and PP points without a PP unit -- leader share of team
            # points ran 0.535 (NHL star ~0.42-0.48) and the soak
            # Art Ross was 145.5 at GPG 2.797. Now: PP goals are
            # scored by a PP unit (PP1 74% of PP goals (beta11 final: 68% overshot low on laneC pop., Ross 103.9), 4F+1D by
            # offensive blend; within-unit scorer weight wg^0.55 --
            # the unit touches the puck, not just the star), and
            # assisters come from the scorer's on-ice unit (his line
            # + a D pair by pair TOI, or his PP unit), with a 22%
            # double-shift/line-blender leak to the full dressed
            # pool. Primary assist stays playmaker-weighted
            # (wa^0.85); the secondary assist -- in reality the
            # diffuse credit, often the point man -- is wa^0.45 with
            # a defenseman boost. Team goals/assists totals are
            # unchanged; points move from the leader to his linemates
            # and unit mates (top decile still separates: L1/PP1
            # membership is the gate), not to depth.
            _lines = [forwards[i * 3:(i + 1) * 3] for i in range(4)]
            _pairs = [defensemen[i * 2:(i + 1) * 2] for i in range(3)]
            _blend = {pl.id: _gw.get(pl.id, 0) + _aw.get(pl.id, 0)
                      for pl in dressed_skaters}
            _f_by_blend = sorted(forwards, key=lambda q: -_blend[q.id])
            _d_by_blend = sorted(defensemen, key=lambda q: -_blend[q.id])
            _pp_units = [(_f_by_blend[:4] + _d_by_blend[:1]),
                         (_f_by_blend[4:8] + _d_by_blend[1:2])]
            _n_pp_goals = min(
                _pp[team.team_name].get('power_play_goals', 0) or 0,
                goals_to_distribute)
            _goal_kinds = []  # parallel to _scorers[team]: 'pp'/'ev'

            def _credit_goal(player, kind):
                player.stats.goals += 1
                player.stats.shots += 1  # Goal counts as shot
                game_goals[player.id] += 1
                _scorers.setdefault(team.team_name, []).append(player)
                _goal_kinds.append(kind)
                if game_goals[player.id] == 3:
                    print(f"🎩 HAT TRICK! {player.first_name} {player.last_name} scores 3 goals!")
                    notable = getattr(self, 'notable_events', None)
                    if notable is None:
                        notable = self.notable_events = []
                    notable.append({
                        'time': 3600, 'period': 3, 'team': team.team_name,
                        'player': player, 'event': 'Hat Trick'
                    })
                    if len(notable) > 200:
                        del notable[:-200]
                self._check_player_records(player)

            # PP goals first: unit draw, then scorer within unit.
            for _ in range(_n_pp_goals):
                _unit = (_pp_units[0] if random.random() < 0.74
                         else _pp_units[1]) or dressed_skaters
                _player = random.choices(
                    _unit,
                    weights=[max(0.01, _gw.get(q.id, 0.01)) ** 0.55
                             for q in _unit])[0]
                _credit_goal(_player, 'pp')
            # Non-PP goals: scorer weight unchanged (talent/deployment
            # exponential); concentration is fixed on the assist and
            # PP channels, not by flattening the scorer draw.
            for _ in range(goals_to_distribute - _n_pp_goals):
                if dressed_skaters:
                    _credit_goal(random.choices(
                        dressed_skaters, weights=_goal_weights)[0], 'ev')

            def _on_ice_unit(scorer, kind):
                if kind == 'pp':
                    for _u in _pp_units:
                        if any(q is scorer for q in _u):
                            return list(_u)
                    return list(_pp_units[0])
                if random.random() < 0.22:
                    return list(dressed_skaters)  # double-shift leak
                _unit = []
                for _ln in _lines:
                    if any(q is scorer for q in _ln):
                        _unit += _ln
                        break
                for _pr in _pairs:
                    if any(q is scorer for q in _pr):
                        _unit += _pr
                        break
                if len(_unit) <= 3 and _pairs:
                    _unit += random.choices(
                        _pairs, weights=[0.45, 0.35, 0.20][:len(_pairs)])[0]
                if len(_unit) <= 2 and _lines:
                    _unit += random.choices(
                        _lines,
                        weights=[0.40, 0.30, 0.20, 0.10][:len(_lines)])[0]
                return _unit or list(dressed_skaters)

            # Distribute assists per goal (beta10 laneB per-goal,
            # beta11 co-presence pool): each goal draws its own 0-2
            # assisters from the on-ice unit, excluding the scorer.
            _goal_assisters = []
            for _gi, _scorer in enumerate(
                    _scorers.get(team.team_name, [])):
                _kind = (_goal_kinds[_gi]
                         if _gi < len(_goal_kinds) else 'ev')
                _na = random.choices([2, 1, 0],
                                     weights=[0.68, 0.30, 0.02])[0]
                _pool = [pl for pl in _on_ice_unit(_scorer, _kind)
                         if pl is not _scorer]
                if not _pool:
                    # Short dressed roster (beta11 census rosters can
                    # dress <12F/6D): unit can collapse to the scorer
                    # alone. Fall back to the dressed pool.
                    _pool = [pl for pl in dressed_skaters
                             if pl is not _scorer]
                # Dedupe (a D scorer's pair can be re-added below)
                # and guard the shrinking pool.
                _pool = list(dict.fromkeys(_pool))
                _picked = []
                for _ai in range(min(_na, len(_pool))):
                    if not _pool:
                        break
                    if _ai == 0:
                        _wts = [max(0.01, _aw.get(q.id, 0.01)) ** 0.85
                                for q in _pool]
                    else:
                        _wts = [max(0.01, _aw.get(q.id, 0.01)) ** 0.45
                                * (1.35 if q in defensemen else 1.0)
                                for q in _pool]
                    _pl = random.choices(_pool, weights=_wts)[0]
                    _picked.append(_pl)
                    _pool = [q for q in _pool if q is not _pl]
                    _pl.stats.assists += 1
                    _assisters.setdefault(team.team_name, []).append(_pl)
                    self._check_player_records(_pl)
                _goal_assisters.append(_picked)

            # PP credit: the PP goals are known by construction now;
            # credit scorer + actual assisters on those goals.
            try:
                for _gi, _kind in enumerate(_goal_kinds):
                    if _kind != 'pp':
                        continue
                    _pl = _scorers[team.team_name][_gi]
                    _pl.stats.power_play_goals = \
                        getattr(_pl.stats, 'power_play_goals', 0) + 1
                    for _ap in _goal_assisters[_gi]:
                        _ap.stats.power_play_assists = \
                            getattr(_ap.stats, 'power_play_assists', 0) + 1
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Penalty minutes cohere with opponent PP opps (2/opps +
            # coincidental/misconduct extras), ~6-12/team.
            _opp_name = (away_team.team_name if team is home_team
                         else home_team.team_name)
            penalty_minutes = (2 * _pp[_opp_name]['power_play_opportunities']
                               + random.choice([0, 0, 2, 2, 5]))
            pim_remaining = penalty_minutes
            # Culprit weighted by indiscipline, same shape as GameSim's
            # background call (SIM TRUTH lane: uniform choice gave
            # discipline/PIM correlation -0.003).
            # Softer than GameSim's 0.2: bulk allocation is the ONLY
            # PIM path, so 0.2 made season PIM/GP vs discipline
            # r=-0.85 (near-deterministic). 0.08 keeps the gradient
            # without discipline being the whole story.
            _pim_weights = [1.0 + max(0.0, (100 - float(
                getattr(q, 'discipline', 70) or 70))) * 0.08
                for q in dressed_skaters]
            while pim_remaining > 0 and dressed_skaters:
                player = random.choices(
                    dressed_skaters, weights=_pim_weights)[0]
                pim = min(pim_remaining, random.choice([2, 2, 2, 4, 5]))
                player.stats.penalties += 1
                player.stats.penalties_in_minutes += pim
                pim_remaining -= pim
            
            # Shots: distribute among skaters, track total for goalie reconciliation
            # NHL: ~30 shots per team per game
            # SOG distribution (SIM TRUTH lane): uniform randint(25,35)
            # gave sd 3.2 truncated at both ends, independent of score
            # or team -- NHL team SOG sd is ~5.5. Gaussian, mean ~29.5,
            # mild score tilt, clamped to a sane range.
            total_shots = max(team_goals, min(50, int(round(
                random.gauss(29.5 + (team_goals - 3) * 0.8, 5.5)))))
            total_shots = max(total_shots, 18)
            team_shots[team.team_name] = total_shots
            _pp[team.team_name]['shots_on_goal'] = total_shots

            # Goal scorers already got +1 shot per goal above; distribute
            # only the remainder or player shots sum to SOG + goals
            # (measured +3.07/team-game, SIM TRUTH lane).
            for _ in range(max(0, total_shots - goals_to_distribute)):
                if dressed_skaters:
                    player = random.choices(
                        dressed_skaters, weights=_goal_weights)[0]
                    player.stats.shots += 1
            
            # Games played: ONLY dressed players (18 skaters)
            for player in dressed_skaters:
                player.stats.games_played += 1
                self._check_player_records(player)
            # Condition wear on the lightweight path too (was GameSim-
            # only, so quick-sim seasons left condition pinned at 100).
            # Synthetic TOI by dressed rank: F lines / D pairs.
            try:
                from condition_system import (apply_postgame_wear as _apw,
                                              next_game_travel as _ngt)
                # Real rest + travel from the schedule when available
                # (gate 2026-12-24: rest was hardcoded 1, travel absent);
                # dateless harnesses keep rest=1 (equilibrium in the
                # Good band, not pinned 100).
                _rest, _travel = 1, 0.0
                try:
                    _sched = getattr(getattr(self, 'league', None),
                                     'schedule', None)
                    _today = getattr(self, 'current_date', None)
                    if _sched and _today is not None:
                        _rest, _travel = _ngt(_sched, team, _today,
                                              home_team)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                _toi_map = getattr(self, '_lw_toi_accum', None)
                if _toi_map is None:
                    _toi_map = self._lw_toi_accum = {}
                for _i, _p in enumerate(forwards):
                    _mins = 18 - (_i // 3) * 3
                    _apw(_p, _mins * 60, 1.0, _rest, travel=_travel)
                    _toi_map[_p.id] = _mins * 60
                for _i, _p in enumerate(defensemen):
                    _mins = 24 - (_i // 2) * 4
                    _apw(_p, _mins * 60, 1.0, _rest, travel=_travel)
                    _toi_map[_p.id] = _mins * 60
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

            # Defensive record: every dressed skater leaves a hits /
            # takeaways / blocks trail (shutdown defensemen need a
            # performance record, not just points). Same shared roll as
            # every other sim path, so evaluator thresholds are uniform.
            try:
                from game_classes import roll_defensive_game_stats as _rdg
                _team_hits = 0
                for player in dressed_skaters:
                    _h, _t, _b = _rdg(player)
                    player.stats.hits += _h
                    _team_hits += _h
                    player.stats.takeaways += _t
                    player.stats.blocked_shots += _b
                _pp[team.team_name]['hits'] = _team_hits
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        
        # Faceoff ledger: shared per-game model (bulk previously had no
        # faceoff record at all). Team totals mirror by construction.
        try:
            from game_classes import roll_faceoff_game_stats as _rfo_lw
            _fo_h, _fo_a = _rfo_lw(
                _dressed_by_team.get(home_team.team_name, []),
                _dressed_by_team.get(away_team.team_name, []))
            for _tn_fo, _fo_map in ((home_team.team_name, _fo_h),
                                    (away_team.team_name, _fo_a)):
                _pp[_tn_fo]['faceoffs_won'] = sum(
                    v[0] for v in _fo_map.values())
                _pp[_tn_fo]['faceoffs_lost'] = sum(
                    v[1] for v in _fo_map.values())
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Goalie stats: shots_against MUST equal opposing team's shots (coherence!)
        for team, team_goals, opp_goals in [(home_team, home_goals, away_goals), (away_team, away_goals, home_goals)]:
            starting_goalie = self._select_starting_goalie(team)
            if not starting_goalie:
                continue
            opp_team_name = away_team.team_name if team == home_team else home_team.team_name
            
            # Shots against = opposing team's total shots, minus
            # empty-net shots (no goalie to beat) -- and GA excludes
            # EN + shootout goals (NHL rule; SIM TRUTH lane).
            _opp_bs = _pp[opp_team_name].get('goals_by_strength') or {}
            _en_against = int(_opp_bs.get('en', 0) or 0)
            _so_against = 1 if _pp[opp_team_name].get('shootout_win') else 0
            shots_against = max(0, team_shots.get(
                opp_team_name, 30) - _en_against)
            opp_goals = max(0, opp_goals - _en_against - _so_against)
            saves = max(0, shots_against - opp_goals)
            
            won = (team_goals > (away_goals if team == home_team
                                 else home_goals))
            shutout = (opp_goals == 0)
            
            starting_goalie.stats.saves += saves
            starting_goalie.stats.shots_against += shots_against
            _pp[team.team_name]['saves'] = saves
            _pp[team.team_name]['shots_against'] = shots_against
            starting_goalie.stats.goals_against += opp_goals
            starting_goalie.stats.games_played += 1
            # Minutes + NHL decision (OTL separate) + recompute:
            # bulk never called _update_goalie_stats, so GAA/SV%
            # stayed 0.00 on every bulk-simmed goalie.
            starting_goalie.stats.minutes_played = float(
                getattr(starting_goalie.stats, 'minutes_played', 0.0)
                or 0.0) + (65.0 if ot_winner_name else 60.0)
            from game_classes import (record_goalie_decision as _rgd_lw,
                                      sync_player_stat_mirrors as _sync_lw)
            _rgd_lw(starting_goalie.stats, won,
                    went_ot=bool(ot_winner_name))
            if shutout:
                starting_goalie.stats.shutouts += 1
            starting_goalie.stats._update_goalie_stats()
            _sync_lw(starting_goalie)
            
            self._check_player_records(starting_goalie)
            
            if shutout:
                print(f"🥅 SHUTOUT! {starting_goalie.first_name} {starting_goalie.last_name} records a shutout!")
        # Plus/minus: EV+SH goals (NHL rule), 5 on-ice skaters a side.
        # Lightweight has no on-ice units, so each qualifying goal
        # credits 5 dressed skaters weighted by deployment rank
        # (forwards list is best-first; top lines are on for more
        # goals both ways). Team sum = 5*(EV+SH for - against).
        try:
            for _tn, _dressed in _dressed_by_team.items():
                if not _dressed:
                    continue
                _opp_tn = (away_team.team_name if _tn == home_team.team_name
                           else home_team.team_name)
                _wts = [max(1.0, 19.0 - i) for i in range(len(_dressed))]
                def _pm_goals(_name):
                    _bs = (_pp.get(_name) or {}).get(
                        'goals_by_strength') or {}
                    return (int(_bs.get('ev', 0) or 0)
                            + int(_bs.get('pk', 0) or 0)
                            + int(_bs.get('en', 0) or 0))
                for _sign, _n in ((1, _pm_goals(_tn)),
                                  (-1, _pm_goals(_opp_tn))):
                    for _ in range(_n):
                        _five = []
                        _pool = list(zip(_dressed, _wts))
                        for _ in range(min(5, len(_pool))):
                            _pick = random.choices(
                                [q[0] for q in _pool],
                                weights=[q[1] for q in _pool])[0]
                            _five.append(_pick)
                            _pool = [q for q in _pool if q[0] is not _pick]
                        for _pl in _five:
                            _pl.stats.plus_minus = int(
                                getattr(_pl.stats, 'plus_minus', 0) or 0) + _sign
            from game_classes import sync_player_stat_mirrors as _sync_pm
            for _dressed in _dressed_by_team.values():
                for _pl in _dressed:
                    _sync_pm(_pl)
        except Exception as _pme:
            print(f"lightweight plus/minus failed: {_pme}")
        # Stash synthetic TOI/fatigue for the batch recorder (quick
        # path player_fatigue was dead). Fatigue ~2.2/min of TOI.
        try:
            _toi_accum = getattr(self, '_lw_toi_accum', {}) or {}
            _fat = {pid: round(sec / 60.0 * 2.2, 1)
                    for pid, sec in _toi_accum.items()}
            _stash = getattr(self, '_lightweight_toi_by_game', None)
            if _stash is None:
                _stash = self._lightweight_toi_by_game = {}
            _stash[(home_team.team_name, away_team.team_name)] = (
                dict(_toi_accum), _fat)
            if len(_stash) > 64:  # bound if recorder never pops
                _stash.clear()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Canonical block stash (ledger v2): the only canonical
        # counts lightweight can honestly emit (allocated goals/
        # assists/SOG/faceoffs).  No RNG, no outcome change; the
        # block is loud-validated and carries unavailable statuses
        # for every state metric instead of invented numbers.
        try:
            import definitions_ledger as _dl_lw2
            _counts = {
                'games': 1,
                'goals_player_credited': sum(
                    len(v) for v in _scorers.values()),
                'assists': sum(len(v) for v in _assisters.values()),
                'shots_on_goal': sum(team_shots.values()),
                'faceoff_draws': sum(
                    int(_pp[t]['faceoffs_won'] or 0)
                    for t in _pp),
            }
            self._last_lightweight_canonical_block = \
                _dl_lw2.make_canonical_block(
                    'lightweight', _counts, segments=None,
                    raw_noncanonical={
                        'pp_opportunities_drawn': {
                            t: _pp[t].get(
                                'pp_opportunities_drawn_raw')
                            for t in _pp},
                        'pp_goals_allocated_capped': {
                            t: _pp[t].get('power_play_goals')
                            for t in _pp},
                    })
        except Exception as _lw_block_e:
            # Loud in the stash, not silent: consumers see why no
            # canonical block exists for this game.
            self._last_lightweight_canonical_block = {
                'generator': 'lightweight',
                'status': 'unavailable',
                'reason': f'canonical block failed validation: '
                          f'{_lw_block_e}'}

    def _lightweight_canonical_block(self):
        """Canonical block for the last lightweight game, or a loud
        unavailable status (preseason path allocates no player
        stats, so even assists cannot be formed honestly)."""
        block = getattr(self, '_last_lightweight_canonical_block',
                        None)
        if block is None:
            import definitions_ledger as _dl_lw3
            return {
                'generator': 'lightweight',
                'status': 'unavailable',
                'reason': 'no lightweight canonical block stashed '
                          '(preseason or lightweight not run)',
                'unavailable': _dl_lw3.unavailable_metrics(
                    'lightweight')}
        return block

    def _late_six_on_five_news(self, home_team, away_team, ctx,
                                 trailing_team_is_home=False):
        """One headline when the late 6v5 produces the tying goal (ot_drama).

        Single hook: uses the existing GameManager -> GUI news path
        (add_news lives on the GUI; the manager only holds it via .app).
        No-op headless. Never raises.
        """
        try:
            _drivers = (ctx or {}).get("drivers") or []
            _flavor = _drivers[0] if _drivers else "Sheer desperation"
            _trail_team = home_team if trailing_team_is_home else away_team
            _lead_team = away_team if trailing_team_is_home else home_team
            _trailing = (getattr(_trail_team, "team_name", "")
                         or "The visitors")
            _story = (
                f"\u00a9 LATE EQUALIZER: {_trailing} pull the goalie and force "
                f"overtime against {getattr(_lead_team, 'team_name', 'the hosts')} -- "
                f"{_flavor.lower()} willed it to OT.")
            _add = getattr(self, "add_news", None) or getattr(
                getattr(self, "app", None), "add_news", None)
            if callable(_add):
                _add(_story)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _check_player_records(self, player):
        """Check if player broke any records and notify if so"""
        # record_manager lives on GameManager (property); in the GUI this was
        # accessed via self.game_manager.record_manager.
        rm = self.record_manager
        # Initialize player in record manager if needed
        tracker = rm.get_or_create_tracker(
            str(player.id), 
            player.full_name, 
            player.team_name,
            player.is_rookie
        )
        
        # Update the tracker with current stats
        rm.player_trackers[str(player.id)] = tracker
        tracker.season_goals = player.goals
        tracker.season_assists = player.assists
        tracker.season_points = player.points
        tracker.season_games = player.games_played
        tracker.season_pim = player.penalty_minutes
        tracker.season_wins = player.wins
        tracker.season_shutouts = player.shutouts
        tracker.career_goals = player.career_goals
        tracker.career_assists = player.career_assists
        tracker.career_points = player.career_points
        tracker.career_games = player.career_games
        tracker.career_wins = player.career_wins
        tracker.career_shutouts = player.career_shutouts
        tracker.longest_point_streak = player.longest_point_streak
        tracker.longest_goal_streak = player.longest_goal_streak
        tracker.hat_tricks_season = player.hat_tricks_season
        tracker.hat_tricks_career = player.hat_tricks_career
        tracker.current_point_streak = player.current_point_streak
        tracker.current_goal_streak = player.current_goal_streak
        
        # Check for broken records
        rm._check_for_records(tracker)
        
        # Show record breaking notifications
        recent_records = rm.get_recent_records(1)  # Just the most recent
        if recent_records and recent_records[-1]['player_id'] == str(player.id):
            self._show_record_notification(recent_records[-1])

    def _show_record_notification(self, record_info):
        """Show a notification when a record is broken.
        Moved from HockeyManagerGUI -- native version uses _ui_notify
        instead of the Tkinter achievement popup."""
        try:
            player_name = record_info['player_name']
            record_type = record_info['record_type'].replace('_', ' ').title()
            new_value = record_info['new_value']
            is_rookie = record_info.get('is_rookie_record', False)
            label = "ROOKIE" if is_rookie else "NHL"
            message = f"{player_name} has set a new {label} {record_type} record with {new_value}!"
            try:
                self.add_news(f"RECORD ALERT: {message}")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self._ui_notify("achievement", "Record Broken", message)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)


    def _select_starting_goalie(self, team):
        """Pick tonight's starting goalie: G1 designation first.

        Beta hunt: this used to ignore team.lineup entirely -- best
        overall started, second-best rotated in at random -- so a
        designated G1 (development starter, tandem choice, weaker
        veteran the GM trusts) never started a bulk game, while
        GameSim/spatial started him every night.  Now:
          * designated G1 is the starter and G2 the backup, in any
            lineup spelling, even when a scratch out-rates them;
          * GM-held lines (line_control == 'gm'): G1 starts, full
            stop (same law GameSim/spatial apply), unless he is
            hard-ineligible, when G2 then best eligible covers;
          * coach/AI lines: sane rotation -- backup share grows
            with the starter's consecutive-starts streak and with
            worn condition (back-to-back cover), shrinks when the
            backup is the worn one;
          * injured/IR/LTIR/suspended/season-ineligible/waiver-wire
            goalies never dress; a skater designated G1 is the
            GM's choice and starts (at the OOP rate in the engines).
        No designation: legacy best-starter/second-best rotation.
        """
        import random

        def _eligible(q):
            return (q is not None
                    and not getattr(q, 'is_injured', False)
                    and not (getattr(q, 'suspension_games_remaining', 0)
                             or 0)
                    and not getattr(q, 'season_ineligible', False)
                    and not getattr(q, 'on_waivers', False)
                    and str(getattr(q, 'ir_status', 'None') or 'None')
                    not in ('IR', 'LTIR'))

        roster = list(getattr(team, 'roster', None) or [])
        by_id = {getattr(q, 'id', None): q for q in roster}
        goalies = sorted(
            [q for q in roster
             if getattr(getattr(q, 'primary_position', None), 'name', '')
             == 'GOALIE' and _eligible(q)],
            key=lambda q: q.overall_rating(), reverse=True)
        designated = {}
        try:
            from position_training import canonical_lineup_slots
            _slots = canonical_lineup_slots(
                getattr(team, 'lineup', None))
            for _slot in ('G1', 'G2'):
                _q = _slots.get(_slot)
                _q = by_id.get(getattr(_q, 'id', None)) if _q else None
                if _q is not None and _eligible(_q):
                    designated[_slot] = _q
        except Exception:
            designated = {}
        starter = designated.get('G1') or (goalies[0] if goalies else None)
        if starter is None:
            return None
        backup = designated.get('G2')
        if backup is None or backup is starter:
            backup = next((q for q in goalies if q is not starter), None)
        if backup is None:
            return starter
        if str(getattr(team, 'line_control', 'coach') or 'coach') == 'gm':
            return starter
        if not hasattr(self, '_goalie_tracker'):
            self._goalie_tracker = {}
        track = self._goalie_tracker.setdefault(
            team.team_name, {'last': None, 'consec': 0})
        # Backup probability grows with the starter's streak
        # (covers back-to-backs) and worn condition.
        p_backup = 0.08 + 0.15 * track['consec']
        try:
            _cond = float(getattr(starter, 'condition', 100.0) or 100.0)
            _bcond = float(getattr(backup, 'condition', 100.0) or 100.0)
            if _cond < 55:
                p_backup += 0.35
            elif _cond < 70:
                p_backup += 0.15
            if _bcond < _cond - 20:
                p_backup -= 0.10
        except Exception:
            pass
        p_backup = max(0.02, min(0.85, p_backup))
        if track['last'] == starter.id and random.random() < p_backup:
            pick = backup
        else:
            pick = starter
        if pick.id == starter.id:
            track['consec'] = (track['consec'] + 1
                               if track['last'] == starter.id else 1)
        else:
            track['consec'] = 0
        track['last'] = pick.id
        return pick


    def _auto_fix_cap(self, team, over_amount):
        """Auto-resolve salary cap: release unsigned players, LTIR eligible
        injured players, demote waiver-safe players to the AHL -- and, when
        the club sits at the dressed 18+2 minimum (where no standalone
        demotion is legal), demote+recall paper transactions that swap a
        waiver-safe player for a cheaper AHL body in one breath.

        Never risks valuable players on waivers, never demotes NMC
        players, never breaks the dressed 18+2 minimum. Applies LTIRs
        before demotions (place_on_ltir snapshots cap space at placement)
        and re-checks the REAL blocker afterwards -- a planning/applying
        mismatch is reported loudly, never silently.

        Returns True when progress was made (or nothing needed doing) and
        False when no safe move exists; the headless blocker loop uses
        this to stop re-running a fix that cannot help instead of burning
        rounds on it.
        """
        try:
            from auto_resolve import (auto_fix_salary_cap,
                                      apply_cap_fix_moves)
            moves, err = auto_fix_salary_cap(team, over_amount)
            applied, skipped = apply_cap_fix_moves(
                team, moves, getattr(self, 'current_date', None))
            _applied_relief = sum(float(ch) for _p, _k, ch in applied)
            _names = ", ".join(
                f"{getattr(p, 'full_name', '?')} ({kind})"
                for p, kind, _ch in applied)
            if not applied:
                if skipped:
                    _sk = "; ".join(
                        f"{getattr(p, 'full_name', '?')}: {why}"
                        for p, why in skipped)
                    self.add_news(f"Auto cap fix: moves refused ({_sk}). "
                                  f"{err or ''}".rstrip())
                elif err:
                    self.add_news(f"Auto cap fix: no safe moves. {err}")
                else:
                    self.add_news("Auto cap fix: already compliant.")
                return False if (err or skipped) else True
            if skipped:
                _sk = "; ".join(
                    f"{getattr(p, 'full_name', '?')}: {why}"
                    for p, why in skipped)
                self.add_news(f"Auto cap fix: skipped {_sk}.")
            # Verify against the REAL blocker, not our own math.
            try:
                _still_blocked = self._cap_compliance_blocker() is not None
            except Exception:
                _still_blocked = True
            if not _still_blocked:
                self.add_news(
                    f"Auto-shed ${_applied_relief/1e6:.2f}M: {_names}. "
                    f"All moves waiver-safe.")
                return True
            if err is None and not skipped:
                # Claimed full coverage and applied everything, yet the
                # blocker stands: planning and applying disagree. Loud
                # tripwire -- and the surviving blocker (not silence) is
                # what stops the day, so this can never soft-lock unnoticed.
                try:
                    from salary_cap_system import cap_breakdown as _bd
                    _b2 = _bd(team)
                    _acct = (f"cap charge ${_b2['total']/1e6:.2f}M vs "
                             f"${_b2['cap']/1e6:.2f}M cap")
                except Exception:
                    _acct = "cap accounting unreadable"
                self.add_news(
                    f"Auto cap fix MISMATCH: applied {_names} "
                    f"(${_applied_relief/1e6:.2f}M) but the cap blocker "
                    f"still stands ({_acct}). Needs manual review.")
                debug_print(
                    f"[cap-autofix] MISMATCH: moves={_names} "
                    f"relief=${_applied_relief:,.0f} team="
                    f"{getattr(team, 'team_name', '?')} {_acct}")
                return True
            # Partial progress: the blocker stands, the reason is explicit,
            # and the next headless round recomputes from the new state.
            self.add_news(
                f"Auto cap fix partial: {_names}. {err or ''}".rstrip())
            return True
        except Exception as e:
            try:
                self.add_news(f"Auto cap fix failed: {e}")
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return False


    def _ai_offseason_captaincy_changes(self):
        """AI torch-passing (captaincy_change.py). Rare, conservative, and
        resolved with the same assess/apply logic the human GM faces."""
        try:
            import captaincy_change as _cc
        except Exception:
            return
        league = getattr(self, "league", None)
        if league is None:
            return
        user_team = getattr(self, "user_team", None)
        try:
            date_str = self.current_date.isoformat()
        except Exception:
            date_str = ""
        for team in (getattr(league, "teams", None) or []):
            try:
                if team is user_team:
                    continue
                if getattr(team, "league_name", "") != "National Hockey League":
                    continue
                report = _cc.ai_consider_captaincy_change(
                    team, league, date_str=date_str)
                if not report:
                    continue
                for line in (report.get("news") or []):
                    try:
                        self.add_news(line)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
            except Exception:
                continue


    def _auto_conduct_entry_draft(self, draft_year):
        """Headless full entry draft: every pick made with the draft board's
        AI selection logic (no UI). Prospects go to team prospect pools.

        Delegates to draft_night.conduct_entry_draft -- the ONE headless
        conductor, shared with the automated season flow. The war room's
        _do_ai_pick uses the same ai_select_prospect, so all three paths
        pick identically.

        DRAFT AGENCY (Muck 2026-10-02): user picks are only auto-drafted
        in bulk-sim harness mode. A real user session parks the draft --
        the conductor defers and the continue-blocker routes the user to
        the war room.
        """
        try:
            from draft_night import conduct_entry_draft
            picks = conduct_entry_draft(
                self.league, draft_year, app=self,
                allow_user_autodraft=getattr(self, '_bulk_simming', False))
            if picks:
                print(f"Auto-draft complete: {len(picks)} picks made.",
                      flush=True)
        except Exception:
            debug_print("Tentpole auto-draft failed (non-fatal):")
            import traceback
            traceback.print_exc()


    def _user_playoff_result(self):
        """(made_playoffs, rounds_won, won_cup) for the user's club.

        Walks the playoff bracket the same way _record_season_to_history
        does. Defensive: any missing piece -> (False, 0, False).
        """
        try:
            user = getattr(getattr(self, 'user_team', None), 'team_name', None)
            if not user:
                return False, 0, False
            pw = (getattr(self, 'open_windows', None) or {}).get('playoffs')
            bracket = None
            if pw is not None and hasattr(pw, 'winfo_exists') \
                    and pw.winfo_exists():
                bracket = getattr(pw, 'playoff_bracket', None)
            if bracket is None:
                bracket = getattr(getattr(self, 'league', None),
                                  'playoff_bracket', None)
            if bracket is None:
                return False, 0, False
            made, rounds = False, 0
            for series_list in (getattr(bracket, 'playoff_series', {})
                                or {}).values():
                for s in series_list or []:
                    t1 = getattr(getattr(s, 'team1', None), 'team_name', None)
                    t2 = getattr(getattr(s, 'team2', None), 'team_name', None)
                    if user not in (t1, t2):
                        continue
                    made = True
                    if getattr(getattr(s, 'winner', None),
                               'team_name', None) == user:
                        rounds += 1
            champ = getattr(bracket, 'stanley_cup_champion', None)
            won_cup = getattr(champ, 'team_name', None) == user
            return made, rounds, won_cup
        except Exception:
            return False, 0, False


    def _career_assistant_advice(self) -> str:
        """Generate a context-aware tip from the assistant coach."""
        import random as _r
        team = self.user_team
        roster = getattr(team, "roster", []) or []
        unhappy = [p for p in roster if (getattr(p, "happiness", 70) or 70) < 40]
        low_morale = sum(1 for p in roster if (getattr(p, "morale", 7) or 7) <= 4)
        tips = []
        if unhappy:
            p = _r.choice(unhappy)
            tips.append(f"{p.first_name} {p.last_name} looks unhappy — maybe a private chat would help (Manager Hub → Squad).")
        if low_morale >= 5:
            tips.append("Dressing-room morale is low. Consider a lighter training week or an encouraging team talk.")
        fx = self.career.training.weekly_effects()
        if fx["injury_risk_mult"] >= 1.5:
            tips.append("This training load is brutal — I'd schedule a recovery week before someone breaks down.")
        if not tips:
            tips.append("The squad looks in good shape. Keep the routine going.")
        return "Morning boss.\n\n" + "\n".join("• " + t for t in tips)


    def _career_board_review(self):
        """Monthly board confidence review email."""
        from game_classes import EmailMessage
        b = self.career.board
        games = self._career_team_games()
        if games == 0:
            return
        points = b.season_wins * 2 + b.season_otl
        pct = points / (games * 2)
        # Board-consequence morale teeth (lane4): consequence_terms'
        # morale_tick was display text only ("players are unsettled")
        # with no caller. Low confidence now actually dips roster
        # morale at each monthly review (-2.0 under 20, -0.5 under
        # 40), based on the confidence the club lived at during the
        # month (pre-review), and the review email says so.
        try:
            _tick = float(b.consequence_terms().get("morale_tick", 0.0))
        except Exception:
            _tick = 0.0
        headline, body = b.monthly_review(pct, self.current_date.isoformat())
        if _tick:
            for _p in (getattr(self.user_team, "roster", []) or []):
                _m = getattr(_p, "morale", 70) or 70
                _p.morale = max(1, min(100, _m + _tick))
            body += (" The uncertainty is reaching the room: roster "
                     "morale dips while the board's confidence is "
                     "this low.")
        # GM stature: the board gives a respected GM a longer leash and a
        # clown GM a shorter one. Drift only (+/-2/mo); results dominate.
        try:
            import reputation_system as _rs
            _drift = _rs.gm_board_drift(b, self.user_team)
            if _drift:
                body += (f" The board also notes your standing around the "
                         f"league ({'growing' if _drift > 0 else 'slipping'}).")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self.send_email_to_user(EmailMessage(
            sender="Board of Directors", sender_type="Owner",
            subject=headline, content=body, date_sent=self.current_date,
            category="General", is_important=b.confidence < 30))
        # Restless board: nudge the GM that they can ask the owner for time.
        if (b.confidence < 40
                and not b._on_or_after(self.current_date.isoformat(),
                                       b.patience_cooldown_until)):
            self.send_email_to_user(EmailMessage(
                sender="Board of Directors", sender_type="Owner",
                subject="The walls are closing in",
                content=("Confidence in your project is fading. If you need "
                         "time to get things together, you can request a "
                         "meeting with the owner from the Manager Hub and ask "
                         "for patience — but choose the moment wisely. A "
                         "refused request makes the next two months harder."),
                date_sent=self.current_date, category="General",
                is_important=True))
        if b.sacked:
            self._career_handle_sack()


    def _career_handle_sack(self):
        """Board has lost patience: game-over flow."""
        # Fire once: without this the dialog + news spam on every subsequent
        # game day / monthly review for the rest of the save.
        if getattr(self.career, 'sack_announced', False):
            return
        self.career.sack_announced = True
        self.add_news("🚨 BREAKING: The board has sacked the manager.")
        try:
            self._ui_notify("warning", "Sacked",
                "The board has lost faith and terminated your contract. "
                "Your career at this club is over.")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Disable further prompts; user can keep browsing but career is over
        self.career.prompts_enabled = False

    def _lightweight_team_stats(self, home_team, away_team, home_goals,
                                away_goals, ot_winner_name=None,
                                fill_shots=False):
        """DEPRECATED (2026-12-29): allocated team_stats; production
        bulk derives team_stats from bulk_event_model events.

        Per-game team_stats for the lightweight path, stashed by
        matchup for the batch recorder. PP/PK mirror exactly (PPG of
        one side IS PKGA of the other); goals_by_period sums to the
        score (OT winner's extra goal lands in period 4)."""
        import random
        _pp = {}
        for _t, _tg, _og, _opp in (
                (home_team, home_goals, away_goals, away_team),
                (away_team, away_goals, home_goals, home_team)):
            from scoring_balance import (LIGHTWEIGHT_PP_OPP_WEIGHTS,
                                         LIGHTWEIGHT_PP_BASE_P)
            _opps = random.choices(
                [0, 1, 2, 3, 4, 5, 6, 7],
                weights=LIGHTWEIGHT_PP_OPP_WEIGHTS)[0]
            # Discipline rate channel (SIM TRUTH lane): bulk PPO was
            # discipline-blind (disc-20 vs disc-95 rosters: 2.79 vs
            # 2.80 PPO/team). Scale by the OPPONENT's mean discipline,
            # centered on the measured league mean 73.3, mean-preserving.
            try:
                _opp_sk = [q for q in (_opp.roster or [])
                           if q.primary_position.name != 'GOALIE'
                           and not getattr(q, 'is_injured', False)]
                if _opp_sk:
                    _od = sum(float(getattr(q, 'discipline', 73) or 73)
                              for q in _opp_sk) / len(_opp_sk)
                    _scale = max(0.45, min(1.9,
                                           1.0 + (73.3 - _od) * 0.016))
                    _scaled = _opps * _scale
                    _opps = int(_scaled) + (1 if random.random()
                                            < _scaled - int(_scaled) else 0)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                _gap = (self._calculate_team_strength(_t)
                        - self._calculate_team_strength(_opp))
            except Exception:
                _gap = 0.0
            _p = max(0.12, min(0.37, LIGHTWEIGHT_PP_BASE_P + _gap * 0.10))
            # Shootout share of OT decisions (NHL ~35%): bulk previously
            # credited every OT winner's goal to a skater + the losing
            # goalie's GA, and had no SO at all (SIM TRUTH lane).
            _so_win = bool(ot_winner_name == _t.team_name
                           and random.random() < 0.35)
            _counted_goals = _tg - (1 if _so_win else 0)
            _ppg = min(_counted_goals, sum(1 for _ in range(_opps)
                                if random.random() < _p))
            # Goals by period: regulation goals split ~31/34/35,
            # OT winner's deciding goal in period 4.
            _reg = _tg - (1 if ot_winner_name == _t.team_name else 0)
            _by_period = {"1": 0, "2": 0, "3": 0}
            for _ in range(max(0, _reg)):
                _by_period[random.choices(
                    ["1", "2", "3"], weights=[31, 34, 35])[0]] += 1
            if ot_winner_name == _t.team_name:
                _by_period["5" if _so_win else "4"] = 1
            # SH / EN allocation from the EV pool (SIM TRUTH lane: both
            # were structurally 0 in bulk; NHL ~0.07 SH and ~0.18 EN
            # goals per team-game). Score unchanged -- composition only.
            _ev = max(0, _counted_goals - _ppg)
            # Beta11 laneB: 0.075 flat gave SH 0.084/t vs event
            # engines 0.018-0.021 and NHL ~0.03; 0.032 lands ~0.036.
            _pk = 1 if (_ev > 0 and random.random() < 0.032) else 0
            _ev -= _pk
            _en = 1 if (_ev > 0 and _tg - _og >= 2
                        and not ot_winner_name
                        and random.random() < 0.42) else 0
            _ev -= _en
            # Canonical status (definitions_ledger v2, pass2 lane1):
            # lightweight is a labelled allocated fallback, not a
            # hockey-state generator.  PP opportunities here are
            # DRAWN from a weights table (no penalty sequence), so
            # PP% is incommensurable and attempts/offside/entries/
            # dwell are unavailable -- loud statuses, never numbers
            # under canonical names.  The legacy
            # power_play_opportunities key (= drawn count) stays for
            # boxscore/season-aggregate compatibility only.
            import definitions_ledger as _dl_lw
            _pp[_t.team_name] = {
                'power_play_opportunities': _opps,
                'pp_opportunities_drawn_raw': _opps,
                'canonical_unavailable':
                    _dl_lw.unavailable_metrics('lightweight'),
                'canonical_provenance': 'allocated',
                'power_play_goals': _ppg,
                'penalty_kill_opportunities': 0,
                'penalty_kill_goals_against': 0,
                'shots_on_goal': (max(_tg, min(50, int(round(
                    random.gauss(29.5 + (_tg - 3) * 0.8, 5.5)))))
                    if fill_shots else 0),
                'goals_for': _tg,
                'goals_against': _og,
                # Filled by _generate_player_stats (goalie reconciliation);
                # without it standings SV% read 0 for every bulk game.
                'saves': 0,
                'shots_against': 0,
                # Filled from the dressed hits roll in
                # _generate_player_stats; preseason gets a team roll.
                'hits': (random.randint(14, 28) if fill_shots else 0),
                'goals_by_period': _by_period,
                'shootout_win': _so_win,
                'faceoffs_won': 0, 'faceoffs_lost': 0,
                'goals_by_strength': {
                    'pp': _ppg, 'pk': _pk, 'ev': _ev, 'en': _en}}
        for _t, _opp in ((home_team, away_team), (away_team, home_team)):
            _pp[_t.team_name]['penalty_kill_opportunities'] = \
                _pp[_opp.team_name]['power_play_opportunities']
            _pp[_t.team_name]['penalty_kill_goals_against'] = \
                _pp[_opp.team_name]['power_play_goals']
            if fill_shots:
                _sa = int(_pp[_opp.team_name].get('shots_on_goal', 0) or 0)
                _pp[_t.team_name]['shots_against'] = _sa
                _pp[_t.team_name]['saves'] = max(
                    0, _sa - int(_pp[_t.team_name]['goals_against']))
        self._last_lightweight_team_stats = _pp
        try:
            _stash = getattr(self, '_lightweight_stats_by_game', None)
            if _stash is None:
                _stash = self._lightweight_stats_by_game = {}
            _stash[(home_team.team_name, away_team.team_name)] = _pp
            _mst = getattr(self, "_bulk_matchups_by_game", None)
            if _mst is None:
                _mst = self._bulk_matchups_by_game = {}
            _mst[(home_team.team_name, away_team.team_name)] = \
                list(result.get("matchups") or [])
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return _pp

    def _lightweight_league_context(self):
        """League-mean lightweight inputs, for league-relative scoring.

        Cached per (league, current_date): production recomputes once
        per sim day; dateless harnesses recompute every 64 calls.
        Returns None (no recentering, legacy absolute anchors) when
        there is no league or too few NHL clubs. See scoring_balance
        LIGHTWEIGHT_LEAGUE_RECENTER for the measured root. Pure read.
        """
        try:
            league = getattr(self, 'league', None)
            teams = [t for t in (getattr(league, 'teams', None) or [])
                     if getattr(t, 'league_name', '') ==
                     'National Hockey League']
            if len(teams) < 8:
                return None
            key = (id(league), str(getattr(self, 'current_date', None)))
            cache = getattr(self, '_lw_league_ctx_cache', None)
            if cache is not None and cache[0] == key:
                if getattr(self, 'current_date', None) is not None:
                    return cache[1]
                if cache[2] < 64:
                    self._lw_league_ctx_cache = (key, cache[1],
                                                 cache[2] + 1)
                    return cache[1]
            from team_fatigue import team_fatigue_factor as _tff
            sums = {'strength': 0.0, 'top15': 0.0, 'offensive': 0.0,
                    'defensive': 0.0, 'fatigue': 0.0}
            n = 0
            for t in teams:
                sk = sorted(
                    (p for p in t.roster
                     if p.primary_position.name != 'GOALIE'
                     and not getattr(p, 'is_injured', False)),
                    key=lambda p: p.overall_rating(), reverse=True)[:15]
                if not sk:
                    continue
                effects = self._calculate_star_player_effects(t)
                sums['strength'] += self._calculate_team_strength(t)
                sums['top15'] += (sum(p.overall_rating() for p in sk)
                                  / len(sk))
                sums['offensive'] += effects['offensive_boost']
                sums['defensive'] += effects['defensive_reduction']
                sums['fatigue'] += _tff(t)
                n += 1
            if n < 8:
                return None
            ctx = {k: v / n for k, v in sums.items()}
            ctx['teams'] = n
            self._lw_league_ctx_cache = (key, ctx, 0)
            return ctx
        except Exception:
            return None

    def _apply_bulk_event_result(self, result, home_team, away_team,
                                 preseason=False):
        """Apply bulk_event_model derived aggregates (ONE TRUTH).

        Stats were derived from generated events; this only books them:
        skater lines, GP, condition wear on derived TOI, goalie line,
        team_stats stash for the batch recorder, canonical block, and
        hit-event injuries through the shared injury tables.
        Preseason books team_stats only -- no season lines move.
        """
        import random as _random
        _pp = {}
        _toi_map = {}
        for _team, _opp in ((home_team, away_team),
                            (away_team, home_team)):
            _side = result["sides"][_team.team_name]
            _pp[_team.team_name] = dict(_side.team_stats)
            if preseason:
                continue
            for _row in _side.stats.values():
                _p = _row["player"]
                _st = _p.stats
                _st.goals += _row["goals"]
                _st.assists += _row["assists"]
                _st.shots += _row["shots"]
                _st.power_play_goals = getattr(
                    _st, "power_play_goals", 0) + _row["pp_goals"]
                _st.power_play_assists = getattr(
                    _st, "power_play_assists", 0) + _row["pp_assists"]
                _st.hits += _row["hits"]
                _st.takeaways += _row["takeaways"]
                _st.blocked_shots += _row["blocks"]
                _st.penalties += _row["penalties"]
                _st.penalties_in_minutes += _row["pim"]
                _st.plus_minus = int(getattr(_st, "plus_minus", 0)
                                     or 0) + _row["plus_minus"]
                _st.games_played += 1
                _toi_map[_p.id] = _row["toi_s"]
                if _row["goals"] >= 3:
                    _notable = getattr(self, "notable_events", None)
                    if _notable is None:
                        _notable = self.notable_events = []
                    _notable.append({
                        "time": 3600, "period": 3,
                        "team": _team.team_name, "player": _p,
                        "event": "Hat Trick"})
                    if len(_notable) > 200:
                        del _notable[:-200]
                self._check_player_records(_p)
            # Condition wear on derived TOI (real rest/travel).
            try:
                from condition_system import (apply_postgame_wear as _apw,
                                              next_game_travel as _ngt)
                _rest, _travel = 1, 0.0
                try:
                    _sched = getattr(getattr(self, "league", None),
                                     "schedule", None)
                    _today = getattr(self, "current_date", None)
                    if _sched and _today is not None:
                        _rest, _travel = _ngt(_sched, _team, _today,
                                              home_team)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                for _row in _side.stats.values():
                    _apw(_row["player"], _row["toi_s"], 1.0, _rest,
                         travel=_travel)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Goalie line derived from on-net events (EN/SO excluded).
            _gl = _side.goalie_line
            _goalie = _gl["player"]
            if _goalie is not None:
                _won = _side.goals > result["sides"][
                    _opp.team_name].goals
                _goalie.stats.saves += _gl["saves"]
                _goalie.stats.shots_against += _gl["shots_against"]
                _goalie.stats.goals_against += _gl["goals_against"]
                _goalie.stats.games_played += 1
                _goalie.stats.minutes_played = float(
                    getattr(_goalie.stats, "minutes_played", 0.0)
                    or 0.0) + (65.0 if result["went_to_ot"] else 60.0)
                from game_classes import (record_goalie_decision as _rgd,
                                          sync_player_stat_mirrors as _sync)
                _rgd(_goalie.stats, _won,
                     went_ot=bool(result["went_to_ot"]))
                if _gl["goals_against"] == 0:
                    _goalie.stats.shutouts += 1
                _goalie.stats._update_goalie_stats()
                _sync(_goalie)
                self._check_player_records(_goalie)
            try:
                from game_classes import sync_player_stat_mirrors as _spm
                for _row in _side.stats.values():
                    _spm(_row["player"])
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        self._last_lightweight_team_stats = _pp
        try:
            _stash = getattr(self, "_lightweight_stats_by_game", None)
            if _stash is None:
                _stash = self._lightweight_stats_by_game = {}
            _stash[(home_team.team_name, away_team.team_name)] = _pp
            _mst = getattr(self, "_bulk_matchups_by_game", None)
            if _mst is None:
                _mst = self._bulk_matchups_by_game = {}
            _mst[(home_team.team_name, away_team.team_name)] = \
                list(result.get("matchups") or [])
            # Item 8: bulk commentary feed summary rides the same
            # stash/pop route as matchups into the game_result.
            _cst = getattr(self, "_bulk_commentary_by_game", None)
            if _cst is None:
                _cst = self._bulk_commentary_by_game = {}
            _cst[(home_team.team_name, away_team.team_name)] = \
                dict(result.get("commentary") or {})
            # Replay truth: bulk finals recorded event_log=[] and no
            # game_stats, so Replay/Box Score were empty for most of
            # the schedule. Stash the canonical conversions of the
            # real generated events/rows for the recorder to pop.
            from bulk_event_model import (replay_event_log as _rel,
                                          replay_game_stats as _rgs)
            _est = getattr(self, "_bulk_event_log_by_game", None)
            if _est is None:
                _est = self._bulk_event_log_by_game = {}
            _est[(home_team.team_name, away_team.team_name)] = \
                _rel(result.get("events") or [])
            _gst = getattr(self, "_bulk_game_stats_by_game", None)
            if _gst is None:
                _gst = self._bulk_game_stats_by_game = {}
            _gst[(home_team.team_name, away_team.team_name)] = \
                _rgs(result)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        if not preseason:
            _fat = {pid: round(sec / 60.0 * 2.2, 1)
                    for pid, sec in _toi_map.items()}
            _tstash = getattr(self, "_lightweight_toi_by_game", None)
            if _tstash is None:
                _tstash = self._lightweight_toi_by_game = {}
            _tstash[(home_team.team_name, away_team.team_name)] = (
                dict(_toi_map), _fat)
            if len(_tstash) > 64:
                _tstash.clear()
            # Hit-event injuries via the shared injury tables.
            try:
                import injury_data as _inj
                for _side, _victim, _hitter in result["injuries"]:
                    if getattr(_victim, "is_injured", False):
                        continue
                    _games, _type, _conc = _inj.hit_injury_spec(
                        _random.randint(1, 4),
                        {"dirty": False, "big": True}, victim=_victim)
                    _inj.apply_injury(
                        _victim,
                        {"games": _games, "type": _type,
                         "concussion": _conc},
                        team=_side.team)
                    if hasattr(self, "notable_events"):
                        self.notable_events.append({
                            "time": 3600, "period": 3,
                            "team": _side.name, "player": _victim,
                            "event": "Injury",
                            "details": f"{_type} ({_games} games)"})
                        if len(self.notable_events) > 200:
                            del self.notable_events[:-200]
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        # Canonical block: bulk events are canonical counts now
        # (entries/attempts/PP sequences generated, not drawn).
        try:
            import definitions_ledger as _dl_bulk
            _counts = {
                "games": 1,
                "goals_player_credited": sum(
                    r["goals"] for s in result["sides"].values()
                    for r in s.stats.values()),
                "assists": sum(r["assists"]
                               for s in result["sides"].values()
                               for r in s.stats.values()),
                "shots_on_goal": sum(
                    s.team_stats["shots_on_goal"]
                    for s in result["sides"].values()),
                "faceoff_draws": sum(
                    s.team_stats["faceoffs_won"]
                    for s in result["sides"].values()),
            }
            self._last_lightweight_canonical_block = (
                _dl_bulk.make_canonical_block(
                    "lightweight", _counts, segments=None,
                    raw_noncanonical={"provenance": "emergent"}))
        except Exception as _blk_e:
            self._last_lightweight_canonical_block = {
                "generator": "lightweight", "status": "unavailable",
                "reason": f"canonical block failed: {_blk_e}"}
        return _pp

    def _simulate_game_lightweight(self, home_team, away_team, preseason=False):
        """Ultra-fast game simulation with individual player effects and realistic scoring distribution.

        preseason: skip the individual season-stat pass -- exhibition
        scores stand, nobody's season line moves."""
        import random
        
        # Calculate base team strengths
        # Beta8 parity: +0.05 inside the 2.5 slope measured a +0.246
        # GPG home edge, roughly double the event-engine target band.
        home_strength = self._calculate_team_strength(home_team) + 0.035
        away_strength = self._calculate_team_strength(away_team)

        # Situations, once per team per game: the situations channel below
        # and the clutch factor both read it; resolving the room twice per
        # team would double its cost for no new information (pure read).
        try:
            from reputation_system import situations_factor as _sff
            _home_sit = _sff(home_team, {}) or {}
            _away_sit = _sff(away_team, {}) or {}
        except Exception:
            _home_sit, _away_sit = {}, {}

        # Add individual star player effects
        home_star_effects = self._calculate_star_player_effects(
            home_team, _home_sit.get("score"))
        away_star_effects = self._calculate_star_player_effects(
            away_team, _away_sit.get("score"))
        
        # Apply star player bonuses to team strength
        home_strength += home_star_effects['offensive_boost']
        away_strength += away_star_effects['offensive_boost']
        
        # Base goal expectation for NHL-like scoring. Anchor lives in
        # scoring_balance (LIGHTWEIGHT_BASE_GOALS): 1.72 measured
        # 2.809 GPG/team healthy / 2.71-2.79 soak vs 2.55-2.65 target.
        try:
            from scoring_balance import LIGHTWEIGHT_BASE_GOALS as _lbg
            base_goals = float(_lbg)
        except Exception:
            base_goals = 1.55
        # 3.20 GPG/team over 384 generated-league games at 2.11 (star
        # offensive_boost saturates ~0.40 for every generated club, so
        # the strength term sits ~+0.9 above the old anchor). 1.62 puts
        # expectation at ~2.62, the GameSim/slider-100 target band.
        # Note: offensive_boost (+0.40) and
        # the home bonus (+0.035) sit INSIDE the strength term, so the 2.5
        # slope scales them too; the anchor absorbs that level shift while
        # the slope carries the team-quality spread. (Recalibrated +0.24
        # when the harness started deep-copying teams per game -- the old
        # aggregate was injury-depressed; the true healthy reference level
        # is ~3.05, not ~2.9.)
        # Slope 2.5 -> 2.2 (2026-12-29 parity): strength already
        # contains top-9F/6D/goalies and offensive_boost re-counts
        # the top-3F inside it; 2.5 compounded into pts_sd ~20
        # (NHL ~13.5). Base goals absorbs the mean shift.
        home_goal_expectation = base_goals + (home_strength - 0.75) * 2.2
        away_goal_expectation = base_goals + (away_strength - 0.75) * 2.2
        # Skater-talent gradient beyond the strength clamp (scoring_balance
        # LIGHTWEIGHT_TALENT_K; factor parity n=384: light +0.45 vs AdvGS
        # +1.15 for talent+8). Mean-preserving around 82.6 top-15 avg.
        try:
            from scoring_balance import (LIGHTWEIGHT_TALENT_K as _ltk,
                                         LIGHTWEIGHT_TALENT_CENTER as _ltc)
            for _t, _side in ((home_team, 'home'), (away_team, 'away')):
                _sk = sorted(
                    (p for p in _t.roster
                     if p.primary_position.name != 'GOALIE'
                     and not getattr(p, 'is_injured', False)),
                    key=lambda p: p.overall_rating(), reverse=True)[:15]
                if _sk:
                    _avg = sum(p.overall_rating() for p in _sk) / len(_sk)
                    _term = _ltk * (_avg - _ltc)
                    if _side == 'home':
                        home_goal_expectation += _term
                    else:
                        away_goal_expectation += _term
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Apply defensive effects (elite goalies/defense reduce opponent scoring)
        home_goal_expectation -= away_star_effects['defensive_reduction']
        away_goal_expectation -= home_star_effects['defensive_reduction']

        # League-relative recentering (scoring_balance
        # LIGHTWEIGHT_LEAGUE_RECENTER, 2026-12-24 decline lane): the
        # absolute anchors above penalise league-wide dressed-pool
        # dilution twice while retained goalies offset ~1/8, collapsing
        # long-run GPG (soak seed404 2.12 -> 1.85, SV .939 by year 5).
        # Add back the league-mean drift vs fresh-league references;
        # team-vs-league spreads (and factor cells) are preserved.
        _lw_ctx = self._lightweight_league_context()
        try:
            from scoring_balance import lightweight_league_correction
            _lw_corr = lightweight_league_correction(_lw_ctx)
        except Exception:
            _lw_corr = 0.0
        home_goal_expectation += _lw_corr
        away_goal_expectation += _lw_corr

        # Allow for low-scoring games but maintain reasonable averages
        home_goal_expectation = max(1.0, min(4.5, home_goal_expectation))
        away_goal_expectation = max(1.0, min(4.5, away_goal_expectation))

        # Installed NHL systems (tactics.py): the single shared tactics
        # channel -- the same matchup_modifiers() the event sims apply per
        # shot. (Factor parity 2026-09-29: the old additive _tactic_shifts
        # double-counted tactics here -- the legacy slider already folds
        # into tactics.py's resolution -- making rush/trap responses ~2x
        # the event sim's. Removed; both engines now read one channel.)
        # Your attack vs their structure; pace moves total goals;
        # PP/PK systems nudge season-level expectations (there is no
        # per-man-advantage state in the lightweight path).
        try:
            import tactics as _tx
            _tx.ensure_team_tactics(home_team)
            _tx.ensure_team_tactics(away_team)
            _mm = _tx.matchup_modifiers(home_team, away_team)
            home_goal_expectation *= _mm["home_goals"] * _mm["pace"]
            away_goal_expectation *= _mm["away_goals"] * _mm["pace"]
            home_goal_expectation *= 1.0 + (_mm["home_pp"] - 1.0) * 0.15
            away_goal_expectation *= 1.0 + (_mm["away_pp"] - 1.0) * 0.15
            # Tactics x home-ice interaction (parity 2026-09-29, lightweight
            # only): in the event sim, rush hockey's extra shot volume
            # interacts with home-ice edges (last change, crowd) so the HOME
            # side converts the extra chances at a higher rate -- the away
            # team's rush boost is partly eaten. The additive lightweight
            # misses this emergent effect; model it as a small dampener on
            # the AWAY tactic multiplier. It fires only when the AWAY team
            # commits to an offensive game (their even-strength tactic --
            # generated clubs all play "Balanced", so ordinary baselines and
            # trap games are exactly untouched), scaled by the actual event
            # level (pace) and their shot volume. The home side is untouched.
            # A few arithmetic ops.
            _es_away = (getattr(away_team, "tactic_even_strength", "Balanced")
                        or "Balanced")
            _rush_posture = {"Very Offensive": 1.0, "Offensive": 0.5}.get(
                _es_away, 0.0)
            if _rush_posture > 0.0:
                _rush_volume = max(0.0, _mm["pace"] - 1.0)
                _away_shot_volume = max(0.0, _mm["away_shot_vol"] - 1.0)
                if _rush_volume > 0.0 and _away_shot_volume > 0.0:
                    _rxhi = (_RUSH_X_HOME_ICE_K * _rush_posture
                             * _rush_volume * _away_shot_volume
                             * _HOME_ICE_EDGE)
                    away_goal_expectation *= max(0.70, 1.0 - _rxhi)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # Situations channel: room + bench + hunger move goal expectation a
        # few percent either way -- the same factor the detailed engines
        # (GameSim, AdvancedGameSim) apply per shot. Computed once per team
        # per game here (see _home_sit/_away_sit above); applies to every
        # team in the league, user or AI.
        # (Replaces the old squad-morale modifier, which situations subsumes.)
        try:
            home_goal_expectation *= float(_home_sit.get("xg_mult", 1.0))
            away_goal_expectation *= float(_away_sit.get("xg_mult", 1.0))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # FM-style squad confidence: raw morale average nudges expectations
        # +/-3% (own channel -- situations reads room structure, this reads
        # the squad's raw confidence level).
        home_goal_expectation *= self._career_morale_modifier(home_team)
        away_goal_expectation *= self._career_morale_modifier(away_team)

        # Persistent condition (rest/travel wear): downside-only so the
        # calibrated fresh/equilibrium start is untouched -- a worn room
        # (avg condition below the ~82 equilibrium) scores less, the
        # lightweight mirror of condition seeding in-game energy in the
        # event engines (differentiation gate 2026-12-24).
        try:
            from condition_system import get_condition as _gc_lw
            for _t, _side in ((home_team, 'home'), (away_team, 'away')):
                _sk = [p for p in (_t.roster or [])
                       if getattr(getattr(p, 'primary_position', None),
                                  'name', '') != 'GOALIE'][:18]
                if _sk:
                    _avg_cond = sum(_gc_lw(p) for p in _sk) / len(_sk)
                    # Beta10 laneB: cap 0.03 -> 0.06. A roster at
                    # condition 35 is gassed, not 3% worse; equilibrium
                    # (~82) still reads exactly 1.0.
                    _cond_mult = 1.0 - min(
                        0.06, max(0.0, 82.0 - _avg_cond) * 0.0015)
                    if _side == 'home':
                        home_goal_expectation *= _cond_mult
                    else:
                        away_goal_expectation *= _cond_mult
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # In-game fatigue (team_fatigue.py): the event sim scales each
        # shooter's shot/deke/pass volume by shift fatigue, paced by the
        # stamina/endurance/durability blend (condition_system, canonical).
        # The ~20% mean scoring drag is already absorbed in the calibrated
        # base_goals; this adds ONLY the team-level variation (iron-lung
        # rooms generate more volume than fragile ones), mean-neutral by
        # construction so the baseline doesn't move. Guarded -> 1.0 when
        # rosters/attributes are missing (exhibition, old saves). Applies
        # to every team, user or AI.
        try:
            from team_fatigue import team_fatigue_factor as _tff
            from scoring_balance import lightweight_fatigue_recenter
            # League-mean fatigue decay is dilution artefact too
            # (1.049 fresh -> 1.011 seed404-2031); restore the fresh
            # mean, keep team-vs-league stamina spread.
            _fat_recenter = lightweight_fatigue_recenter(_lw_ctx)
            home_goal_expectation *= _tff(home_team) * _fat_recenter
            away_goal_expectation *= _tff(away_team) * _fat_recenter
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        
        # Scoring Rate slider: same league rule as the event engines,
        # applied once to goal expectation before the score draw.
        try:
            from scoring_balance import resolve_scoring_rate
            _sr = resolve_scoring_rate(
                getattr(self, 'league', None),
                getattr(getattr(self, 'game_manager', None), 'league', None))
            # resolve falls back to 1.0; prefer active mirror if league
            # carries no explicit value beyond the dataclass default is
            # indistinguishable -- league value is authoritative anyway.
            if _sr != 1.0:
                home_goal_expectation *= _sr
                away_goal_expectation *= _sr
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

        # ONE TRUTH (2026-12-29): goals are no longer drawn and then
        # allocated backwards.  The expectations above (strength,
        # stars, tactics, situations, morale, condition, fatigue,
        # scoring slider) feed bulk_event_model, which generates
        # chronological possession/penalty/shot events -- the coarse
        # coarsening of GameSim/spatial -- and every stat (score, PP,
        # shots, assists off the touch ledger, TOI, plus-minus,
        # goalie line, hit injuries) is derived from those events.
        # Clutch survives as a small expectation tilt (close-game
        # finishing), same direction as the old close-game coin.
        try:
            _clutch_diff = (home_star_effects["clutch_factor"]
                            - away_star_effects["clutch_factor"])
            home_goal_expectation += max(-0.08, min(0.08,
                                                    _clutch_diff * 0.10))
            away_goal_expectation -= max(-0.08, min(0.08,
                                                    _clutch_diff * 0.10))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Parity engine (shared decision GameSim/AdvGS already
        # apply): bulk was the one path without it, so most of the
        # schedule got no form/coach-adjustment/target-on-back
        # compression -- a direct contributor to 136-47 standings.
        # Expectation is bulk's shot-quality channel. Preseason
        # exhibitions neither apply nor record (form/table are
        # regular-season state).
        if not preseason:
            try:
                import parity_engine as _pe_bulk
                home_goal_expectation *= _pe_bulk.pregame_multiplier(
                    home_team, away_team)
                away_goal_expectation *= _pe_bulk.pregame_multiplier(
                    away_team, home_team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        from bulk_event_model import simulate_bulk_game as _sbg
        _result = _sbg(
            home_team, away_team, home_goal_expectation,
            away_goal_expectation,
            home_goalie=self._select_starting_goalie(home_team),
            away_goalie=self._select_starting_goalie(away_team))
        home_goals, away_goals = _result["score"]
        went_to_ot = bool(_result["went_to_ot"])
        winner = home_team if home_goals > away_goals else away_team
        loser = away_team if winner is home_team else home_team
        self._apply_bulk_event_result(_result, home_team, away_team,
                                      preseason=preseason)
        if not preseason:
            try:
                import parity_engine as _pe_bulk2
                _pe_bulk2.record_result(
                    home_team, away_team, home_goals > away_goals,
                    went_ot=went_to_ot)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        return winner, loser, (home_goals, away_goals), went_to_ot

    def _try_ai_ai_deadline_deal(self, initiator, teams, te, tsl, mgr):
        """One AI-initiated deadline deal. Seller moves a veteran for a
        pick/prospect; the buyer side goes through the real AI evaluation
        (ai_consider_trade + situational context). Returns True on a deal."""
        import random
        from game_classes import DraftPick
        iname = getattr(initiator, 'team_name', '')
        stance = tsl.stance(self, iname)
        # Pair sellers with buyers; anyone else shops opportunistically.
        partners = [t for t in teams if t is not initiator]
        random.shuffle(partners)
        seller, buyer = None, None
        if stance == 'seller':
            seller = initiator
            buyer = next((t for t in partners
                          if tsl.stance(self, getattr(t, 'team_name', ''))
                          in ('buyer', 'bubble')), None)
        else:
            buyer = initiator
            seller = next((t for t in partners
                           if tsl.stance(self, getattr(t, 'team_name', ''))
                           == 'seller'), None)
        if seller is None or buyer is None:
            return False
        # Seller's piece: highest-value veteran (30+) on an expiring-ish deal.
        # Clause-aware: a veteran whose NTC/NMC vetoes the move to this
        # buyer is skipped unless he'd waive for them (waiver stamped so
        # the trade preflight honors it).
        vets = [p for p in getattr(seller, 'roster', [])
                if getattr(p, 'age', 0) >= 29]
        if not vets:
            vets = list(getattr(seller, 'roster', []))
        if not vets:
            return False
        try:
            vets.sort(key=lambda p: te.player_trade_value(
                p, perceiver_team=seller), reverse=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        piece = None
        for _vet in vets:
            _vetoes = te.trade_vetoes(seller, buyer, [_vet])
            if not _vetoes:
                piece = _vet
                break
            _ok, _why = te.will_waive_ntc(_vet, seller, buyer)
            if _ok:
                try:
                    _vet.contract.ntc_waiver_for = getattr(
                        buyer, 'team_name', '')
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                piece = _vet
                break
            print(f"deadline: {getattr(_vet, 'full_name', '?')} vetoed "
                  f"a move to {getattr(buyer, 'team_name', '?')} ({_why})")
        if piece is None:
            return False
        # Buyer's payment: a mid-round pick they own, else a prospect.
        payment = None
        try:
            for yr, picks in getattr(buyer, 'draft_picks', {}).items():
                for pk in picks:
                    if (isinstance(pk, DraftPick)
                            and getattr(pk, 'current_team', '')
                            == getattr(buyer, 'team_name', '')
                            and pk.round in (2, 3, 4)):
                        payment = pk
                        break
                if payment:
                    break
        except Exception:
            payment = None
        if payment is None:
            prospects = [p for p in getattr(buyer, 'roster', [])
                         if getattr(p, 'age', 99) <= 23]
            try:
                prospects.sort(key=lambda p: te.player_trade_value(
                    p, perceiver_team=buyer))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            payment = prospects[0] if prospects else None
        if payment is None:
            return False
        sname = getattr(seller, 'team_name', '')
        bname = getattr(buyer, 'team_name', '')
        try:
            sit = tsl.situational_context(self, buyer, seller)
            # NOTE: user_assets = what the buyer RECEIVES ([piece]),
            # partner_assets = what the buyer GIVES ([payment]).
            resp = te.ai_consider_trade(buyer, [piece], [payment],
                                        user_team=seller, patience=1.0,
                                        situational=sit)
        except TypeError:
            # Older ai_consider_trade without the situational kwarg
            resp = te.ai_consider_trade(buyer, [piece], [payment],
                                        user_team=seller, patience=1.0)
        except Exception:
            return False
        if resp.decision != 'accept':
            # Deal died: the stamped single-use waiver must not survive it.
            try:
                if piece is not None and getattr(piece, "contract", None) \
                        is not None:
                    piece.contract.ntc_waiver_for = ""
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return False
        try:
            trade = te.execute_trade(seller, buyer, [piece], [payment],
                                     date_str=self.current_date.isoformat(),
                                     league=getattr(self, "league", None))
        except Exception:
            try:
                if piece is not None and getattr(piece, "contract", None) \
                        is not None:
                    piece.contract.ntc_waiver_for = ""
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            return False
        if getattr(trade, 'summary', '').startswith("BLOCKED:"):
            # Clause veto at completion -- nothing moved, announce nothing.
            try:
                if piece is not None and getattr(piece, "contract", None) \
                        is not None:
                    piece.contract.ntc_waiver_for = ""
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            print(f"deadline deal blocked: {trade.summary}")
            return False
        # (Fresh start + steal watch now fire authoritatively inside
        # trade_engine.execute_trade -- every trade path gets them.)
        # Break the news: ticker + inbox.
        pay_label = te.asset_label(payment)
        piece_label = te.asset_label(piece)
        story = (f"TRADE: {bname} acquires {piece_label} from {sname} "
                 f"for {pay_label}.")
        try:
            mgr.breaking_news.append({'time': mgr.clock_display(),
                                      'story': story})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            from game_classes import EmailGenerator
            email = EmailGenerator.create_league_announcement_email(
                f"🚨 Deadline Deal: {piece_label} to {bname}", story)
            email.is_urgent = True
            email.priority = 4
            self.send_email_to_user(email)
        except Exception as _ee:
            print(f"WARNING: deadline-deal email failed: {_ee}")
        try:
            mgr.deadline_stats['total_trades'] += 1
            mgr.deadline_stats['players_moved'] += 1
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        print(f"⏰ {story}")
        return True

    def _update_offseason_reputations(self):
        """Offseason rollover: controversy cooldown, staff rep, Cup bonus.

        MUST run before league.end_of_season() -- standings (win%) are wiped
        by initialize_standings() inside it.
        """
        try:
            import reputation_system as rs
        except ImportError:
            return
        # Resolve the Cup champion from the playoff window, if one was played.
        champion_name = None
        bracket = None
        champ = None
        try:
            pw = self.open_windows.get('playoffs')
            if pw is not None and pw.winfo_exists():
                bracket = getattr(pw, 'playoff_bracket', None)
            if bracket is None:
                bracket = getattr(getattr(self, 'league', None),
                                  'playoff_bracket', None)
            if bracket is not None:
                champ = getattr(bracket, 'stanley_cup_champion', None)
                champion_name = getattr(champ, 'team_name', None)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Bucket 5 (Muck 2026-10-02): cross-season fanbase memory.
        # Cup wins buy goodwill; missing playoffs extends the losing streak.
        try:
            from fan_narratives import apply_season_memory
            playoff_teams = set()
            try:
                if bracket is not None:
                    # Collect playoff participants from the bracket
                    for rnd in getattr(bracket, 'rounds', []) or []:
                        for series in getattr(rnd, 'series', []) or []:
                            for t in (getattr(series, 'home_team', None),
                                     getattr(series, 'away_team', None)):
                                tn = getattr(t, 'team_name', getattr(t, 'name', None))
                                if tn:
                                    playoff_teams.add(str(tn))
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            for _t in getattr(getattr(self, 'league', None), 'teams', []) or []:
                try:
                    _tn = str(getattr(_t, 'name', ''))
                    _won = bool(champion_name and _tn == str(champion_name))
                    _po = _tn in playoff_teams or _won
                    apply_season_memory(_t, won_cup=_won, made_playoffs=_po)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # League-average scoring pace for the reputation recompute below.
        league_avg_ppg = 0.8
        try:
            _tp = _tg = 0
            for _t in self.league.teams:
                for _p in getattr(_t, 'roster', []) or []:
                    _s = getattr(_p, 'stats', None)
                    _g = int(getattr(_s, 'games_played', 0) or 0)
                    if _g > 0:
                        _tg += _g
                        _tp += int(getattr(_s, 'goals', 0) or 0) + int(
                            getattr(_s, 'assists', 0) or 0)
            if _tg > 0:
                league_avg_ppg = _tp / _tg
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        # Jack Adams: most overachieving coach -- the same race the awards
        # ceremony uses. Matched to a Staff object once, up front.
        adams_staff = None
        try:
            import coach_records as _cr0
            from awards_race import adams_race as _ar0
            _race = _ar0(self.league.teams)
            if _race:
                adams_staff = _cr0.find_coach(
                    self.league.teams, _race[0].get("coach"),
                    _race[0].get("team"))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        season_start = f"{self.league.season_year}-09-01"
        for team in self.league.teams:
            st = self.league.standings.get(team.team_name, {})
            w = st.get('W', st.get('Wins', 0))
            l = st.get('L', st.get('Losses', 0))
            otl = st.get('OTL', 0)
            win_pct = w / max(1, w + l + otl)
            is_champ = champion_name is not None and team.team_name == champion_name
            # Playoff result for the record book + playoff-success reputation.
            # 4 = Cup, 3 = lost Final, 2 = lost Division Finals, 1 = lost
            # earlier, 0 = missed.
            playoff_rounds_won = 0
            playoff_result = "Missed playoffs"
            try:
                import coach_records as _crp
                playoff_result = _crp.playoff_result_for_team(
                    team, bracket, champ)
                playoff_rounds_won = {
                    "Won Stanley Cup": 4, "Lost Stanley Cup Final": 3,
                    "Lost Division Finals": 2, "Lost Division Semifinals": 1,
                }.get(playoff_result, 0)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            try:
                import accolades as _acc
                import coach_records as _crr
                _syr = getattr(self.league, "season_year", 0)
                _slabel = _crr.season_label(_syr)
                # Trophy-case year labels banked this season: ceremony year
                # ("2027") for the awards show, season label ("2026-27")
                # for the Cup/Smythe. Both count as "this season".
                _season_labels = {str(_syr + 1), _slabel}
            except Exception:
                _season_labels = set()
            # Captaincy growth: the room's regime figure for mentorship
            # (best letter-wearer's leadership). Computed once per team,
            # before any leadership moves, so every learner sees the same
            # number regardless of roster order.
            _cg_mentor_lead = None
            try:
                for _cap in team.roster:
                    if getattr(_cap, "captaincy", "") in ("C", "A"):
                        _cl = float(getattr(_cap, "leadership", 0) or 0)
                        _cg_mentor_lead = max(_cl, _cg_mentor_lead or 0)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            for p in team.roster:
                incidents = sum(
                    1 for e in getattr(p, 'controversy_history', []) or []
                    if isinstance(e, dict) and e.get('date', '') >= season_start
                )
                rs.decay_controversy(p, incidents_this_season=incidents,
                                     team=team,
                                     coach=getattr(team, 'head_coach', None),
                                     win_pct=win_pct)
                if is_champ:
                    rs.award_championship(
                        p,
                        season_year=int(
                            getattr(self.league, "season_year", 0)
                            or 0))  # +8, ratchet-safe, season-idempotent
                    # The captain who lifts the Cup banks a little extra
                    # standing -- leading a champion is the signature
                    # leadership credential.
                    try:
                        import captaincy_growth as _cg1
                        _cg1.cup_captain_rep_bonus(
                            p, is_champ=is_champ,
                            season_year=int(
                                getattr(self.league, "season_year", 0)
                                or 0))
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    # Trophy case: bank the Cup on every champion-roster
                    # player, labeled by season (e.g. "2026-27").
                    # Idempotent -- re-runs never duplicate.
                    try:
                        import accolades as _acc
                        _syr = getattr(self.league, "season_year", 0)
                        if _acc.bank_accolade(
                                p, "stanley_cup",
                                f"{_syr}-{str(_syr + 1)[-2:]}"):
                            # Legacy counter: career Cups. Idempotent via
                            # bank_accolade's True-on-new-add return, so
                            # immortality snapshots see the real total.
                            p.stanley_cups = int(
                                getattr(p, "stanley_cups", 0) or 0) + 1
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Playoff success builds reputation for every playoff team,
                # scaled by round. Recomputed from the trophy case (single
                # source of truth) so the Conn Smythe stacks with
                # regular-season awards instead of overwriting them.
                # Ratchet-safe: reputation never decreases.
                if playoff_rounds_won > 0:
                    try:
                        _awards = [
                            e.get("award")
                            for e in getattr(p, 'career_accolades', []) or []
                            if isinstance(e, dict)
                            and str(e.get("year")) in _season_labels]
                        _ps = getattr(p, 'stats', None)
                        rs.update_player_reputation(
                            p,
                            season_points=int(
                                getattr(_ps, 'goals', 0) or 0) + int(
                                getattr(_ps, 'assists', 0) or 0),
                            games_played=int(
                                getattr(_ps, 'games_played', 0) or 0),
                            league_avg_ppg=league_avg_ppg,
                            awards=_awards,
                            playoff_rounds_won=playoff_rounds_won)
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                # Captaincy forges leaders: tenure + team results + personal
                # impact grow leadership (the Toews/Crosby arc). Additive --
                # the development engine is never touched. Season-stamped
                # inside the module, so re-runs are safe.
                try:
                    import captaincy_growth as _cg2
                    _cg_res = _cg2.apply_captaincy_growth(
                        p,
                        season_year=int(
                            getattr(self.league, "season_year", 0) or 0),
                        win_pct=win_pct,
                        playoff_rounds_won=playoff_rounds_won,
                        is_champ=is_champ,
                        league_avg_ppg=league_avg_ppg)
                    _cg_story = _cg_res.get("milestone_story")
                    if _cg_story:
                        # add_news lives on the GUI; the manager only holds
                        # it via .app.
                        _cg_add = getattr(getattr(self, "app", None),
                                          "add_news", None)
                        if callable(_cg_add):
                            _cg_add(_cg_story)
                    # The Yzerman effect: young letter-less players absorb
                    # leadership from an elite, winning room.
                    _cg2.apply_mentorship_growth(
                        p,
                        season_year=int(
                            getattr(self.league, "season_year", 0) or 0),
                        win_pct=win_pct,
                        playoff_rounds_won=playoff_rounds_won,
                        is_champ=is_champ,
                        best_letter_leadership=_cg_mentor_lead)
                    # Legendary captain: the completed Toews/Crosby/Yzerman
                    # arc. Stamped once (flags + team icon status); the
                    # story fires exactly once.
                    try:
                        _cg_syr = int(
                            getattr(self.league, "season_year", 0) or 0)
                    except Exception:
                        _cg_syr = 0
                    if _cg2.stamp_legendary_captain(
                            p, getattr(team, "team_name", "") or "",
                            season_year=_cg_syr):
                        _cg_add2 = getattr(getattr(self, "app", None),
                                           "add_news", None)
                        if callable(_cg_add2):
                            _cg_nm = getattr(p, "full_name", None) \
                                or "The captain"
                            _cg_tn = getattr(team, "team_name", "") \
                                or "the franchise"
                            _cg_add2(
                                f"\u00a9 {_cg_nm} has completed the "
                                f"captain's arc: a LEGENDARY CAPTAIN, the "
                                f"face of {_cg_tn}.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
            for s in getattr(team, 'staff', []) or []:
                is_adams = adams_staff is not None and s is adams_staff
                # +12 for a Cup on the 0-100 career scale; +8 for a Jack
                # Adams; win% moves the rest.
                rs.update_staff_reputation(s, team_win_pct=win_pct,
                                           championships=1 if is_champ else 0,
                                           jack_adams=is_adams)
                # Year-by-year coaching record (head coaches AND assistants):
                # the hiring/firing evidence on the staff card Record tab.
                # Idempotent per (season, team).
                try:
                    import coach_records as _cr2
                    import accolades as _acc2
                    if _cr2.is_coaching_role(s):
                        _syr2 = getattr(self.league, "season_year", 0)
                        _slabel2 = _cr2.season_label(_syr2)
                        _cr2.record_staff_season(
                            s, _slabel2, team.team_name, w, l, otl,
                            playoff_result, jack_adams=is_adams)
                        if is_adams:
                            _acc2.bank_accolade(s, "jack_adams", _slabel2)
                        if is_champ:
                            _acc2.bank_accolade(s, "stanley_cup", _slabel2)
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Another year with the club: the shelf-life clock ticks.
                try:
                    s.years_with_team = (getattr(s, 'years_with_team', 0) or 0) + 1
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                # Coach volatility: losing humbles, a new sweater reforms.
                rs.decay_controversy(s, team=team, win_pct=win_pct)
                # Coach influence: recent success builds it, losing burns it.
                rs.develop_coach_influence(s, win_pct=win_pct, is_champ=is_champ,
                                           roster=team.roster)
            # Stash team results for the staff breakthrough roll: it runs
            # inside league.end_of_season(), after the standings are wiped,
            # so the season's shape has to be captured here. One-shot cache
            # -- the rollover consumes and clears it.
            try:
                _src = getattr(self.league, "_staff_results_cache", None)
                if not isinstance(_src, dict):
                    _src = {}
                    self.league._staff_results_cache = _src
                _src[team.team_name] = {
                    "w": w, "l": l, "otl": otl, "win_pct": win_pct,
                    "playoff": playoff_result, "champ": bool(is_champ),
                    "adams_id": getattr(adams_staff, "id", None),
                }
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            # Roster churn snapshot for next season's situations factor
            # (gelling vs battle-tested core). Once per team per offseason.
            try:
                rs.snapshot_roster_churn(team)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _validate_season_continuity(self) -> bool:
        """Guard: season year must follow recorded history without gaps.

        Season transition (Muck 2026-10-02): the season year derives from
        actual game state, not date arithmetic. This validates that
        league.season_year is continuous with the seasons recorded in
        league_history -- no skipped seasons, no double-counting.

        Called from _start_offseason before the rollover. Returns True
        when continuous (or when there's no history yet to check against);
        returns False and logs loudly when a break is detected. Never
        raises, never mutates -- detection only, so a false positive can
        never corrupt numbering.
        """
        try:
            league = getattr(self, "league", None)
            if league is None:
                return True
            season_year = int(getattr(league, "season_year", 0) or 0)
            hist = getattr(self, "league_history", None)
            seasons = list(getattr(hist, "seasons", None) or [])
            if not seasons or not season_year:
                return True  # new career or no history -- nothing to check
            years = sorted(int(s.get("year", 0) or 0) for s in seasons
                           if isinstance(s, dict))
            years = [y for y in years if y]
            if not years:
                return True
            last_recorded = years[-1]
            # Normal mid-season state: the current season (season_year) is
            # in progress and not yet recorded, so it should be exactly
            # one past the last recorded season.
            # At _start_offseason post-record: _record_season_to_history
            # runs before the rollover, so season_year may EQUAL the
            # last recorded year (the just-finished season).
            # Either way, a gap of 2+ means a season was skipped.
            ok_continuous = (season_year == last_recorded or       # just recorded
                            season_year == last_recorded + 1)   # mid-season
            if not ok_continuous:
                try:
                    self.add_news(
                        f"⚠️ Season continuity break: league season_year is "
                        f"{season_year} but league history's last recorded "
                        f"season is {last_recorded}. A season may have been "
                        f"skipped by date manipulation -- numbering will "
                        f"not auto-correct; check the save.")
                except Exception:
                    _log.debug("suppressed exception", exc_info=True)
                return False
            # Internal gap check: recorded history itself must be gapless.
            for prev, cur in zip(years, years[1:]):
                if cur != prev + 1:
                    try:
                        self.add_news(
                            f"⚠️ Season history gap: recorded seasons jump "
                            f"from {prev} to {cur}.")
                    except Exception:
                        _log.debug("suppressed exception", exc_info=True)
                    return False
            return True
        except Exception:
            return True  # never block the transition on a guard failure

    def _weekly_coaching_mults(self, team, player, attrs, _cache,
                               assignment="nhl"):
        """Per-attribute coaching multipliers for the weekly all-team
        development tick. Same practice_breakdown math as practice
        sessions (drill knowledge, archetype affinity, attitude, fit,
        system) -- one mechanic for all 32 clubs, user and AI alike.
        D8: `assignment` ("nhl" | "ahl" | "overseas") splits the quality
        behind the bench by roster. Additive: returns 1.0 for anything it
        can't price. Never raises.
        """
        try:
            import coach_practice as _cp
        except Exception:
            return {}
        out = {}
        for attr in attrs:
            drill = _cp.attribute_drill(attr)
            if drill is None or not hasattr(player, attr):
                continue
            # Keyed by team AND assignment too: the same player object must
            # never borrow another club's staff pricing or another
            # roster's bench quality.
            key = (id(team), id(player), drill, assignment)
            mult = _cache.get(key)
            if mult is None:
                try:
                    mult = float(_cp.practice_breakdown(
                        team, player, drill,
                        assignment=assignment).get("total_mult", 1.0))
                except Exception:
                    mult = 1.0
                _cache[key] = mult
            out[attr] = mult
        return out

    def generate_trade_package(self, team, player_wanted, target_value):
        """Generate a trade package from the specified team targeting the given value.

        Priced through the offering club's eye (pass 4): its own
        roster exact, the wanted player at its belief overall."""
        team_players = sorted(
            team.roster,
            key=lambda p: self.calculate_player_value(
                p, perceiver_team=team),
            reverse=True)

        # Don't offer top 3 players unless getting a superstar
        # (superstar as this club perceives him).
        try:
            from scouting_profiles import belief_overall
            _wanted_belief = float(belief_overall(player_wanted,
                                                  team=team))
        except Exception:
            _wanted_belief = 70.0
        if _wanted_belief < 85:
            team_players = team_players[3:]
            
        # Don't offer more than 3 players
        max_players_to_offer = 3
        
        # Start with empty package
        package = []
        package_value = 0
        
        # Try to find a single player close to the target value
        for potential_player in team_players:
            player_value = self.calculate_player_value(
                potential_player, perceiver_team=team)
            
            # Ideal single-player trade (within 10% of target)
            if 0.9 * target_value <= player_value <= 1.1 * target_value:
                return [potential_player]
        
        # If no ideal single player, build a package
        for potential_player in team_players:
            if len(package) >= max_players_to_offer:
                break
                
            player_value = self.calculate_player_value(
                potential_player, perceiver_team=team)
            
            # Don't add players worth too little
            if player_value < target_value * 0.1:
                continue
                
            # Add player to package
            package.append(potential_player)
            package_value += player_value
            
            # If we've reached or exceeded target value, we're done
            if package_value >= target_value * 0.9:
                break
        
        # Only return package if it's worth at least 85% of target value
        if package and package_value >= target_value * 0.85:
            return package
            
        return None
    
    def present_trade_offers(self, offers):
        """Route AI trade offers to the inbox as negotiable proposals.

        FM24/EHM-style: no blocking modal. Each offer becomes a live
        negotiation the user can accept, decline, or counter on their own
        time -- closing everything in between answers nothing.
        """
        if not offers:
            return
        import trade_negotiation as tn

        # Group offers by player
        offers_by_player = {}
        for offer in offers:
            player = offer['player_wanted']
            if player not in offers_by_player:
                offers_by_player[player] = []
            offers_by_player[player].append(offer)

        # Add to news log
        self.news_log.append({
            'date': self.current_date,
            'story': f"Trade offers received for {len(offers_by_player)} player(s) on your trade block."
        })

        # One live negotiation per offer, delivered to the inbox
        for player, player_offers in offers_by_player.items():
            for offer in player_offers:
                try:
                    tn.incoming_offer(self, offer['team'],
                                      offer['offer'], player_wanted=player)
                except Exception as e:
                    print(f"incoming trade offer failed (non-fatal): {e}")
    
    def _log_slate_fallback(self, home_team, away_team, game_date, err,
                            tier, detail=""):
        """LOUD logging for every slate-guarantee fallback. Never silent.

        Prints a 🛟 SLATE-GUARANTEE line with game, error and fallback
        tier (plus the BUG-001 full traceback), bumps the
        self._slate_fallbacks counter, and appends to the news log when
        one exists.
        """
        try:
            self._slate_fallbacks = \
                int(getattr(self, '_slate_fallbacks', 0) or 0) + 1
        except Exception:
            self._slate_fallbacks = 1
        _hn = getattr(home_team, 'team_name', '?')
        _an = getattr(away_team, 'team_name', '?')
        _line = (f"🛟 SLATE-GUARANTEE [{tier}] {game_date} {_an} @ {_hn}: "
                 f"{err}"
                 + (f" -- {detail}" if detail else "")
                 + f" (fallback #{self._slate_fallbacks})")
        print(_line)
        try:
            import traceback as _tb
            _tb.print_exc()
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        try:
            _nl = getattr(self, 'news_log', None)
            if isinstance(_nl, list):
                _d = getattr(self, 'current_date', None) or game_date
                _nl.append({
                    'date': _d,
                    'story': (f"🛟 Slate guarantee ({tier}): {_an} @ {_hn} "
                              f"simmed via fallback sim ({err}).")})
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def career(self):
        """Lazy FM-style career state, stored on the GameManager so it survives."""
        gm = self.game_manager
        career = getattr(gm, "career", None)
        if career is None:
            career = manager_career.CareerState()
            gm.career = career
        # Apply the "GM can be sacked" setting (Muck's flag)
        try:
            can_sack = self.get_settings().get('career', {}).get('gm_can_be_sacked', True)
            career.board.can_be_sacked = bool(can_sack)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return career

    def prompts_enabled(self, *args, **kwargs):
        """Generic shim: no-op (auto-generated, method not found in main.py)."""
        self._ui_notify('prompts_enabled', *args, **kwargs)








def launch_game_viewer_with_sim(home_team, away_team, launch_game_viewer=None):
    """Run a watched game on the authoritative spatial engine and
    launch the host-provided viewer with its event log.

    Lane I (Caleb rule: spatial is authoritative when watched): this
    legacy entry point previously instantiated simulation.GameSim --
    a second, divergent watched engine. It now routes to
    SpatialHockeySim, the same engine native_ui/screens/watch.py
    uses. There is no silent fallback: if the spatial engine is
    unavailable or the game does not complete, this raises instead
    of quietly simming on another engine.

    Pass6 caller migration: the Tk viewer is host-provided (legacy
    main passes GAME_VIEWER.launch_game_viewer, which it already
    imports). game_manager no longer imports GAME_VIEWER, so the
    native bundle does not ship it. Without a viewer the sim still
    runs and returns its result; the missing viewer is stated, not
    silently faked.
    """
    print("Starting spatial hockey simulation (watched engine)...")
    from spatial_hockey_engine import SpatialHockeySim
    sim = SpatialHockeySim(home_team, away_team)
    winner, loser, scores, events, notable_events = sim.run()

    # scores is (home, away), not (winner, loser).
    print(f"Simulation complete! {home_team.team_name} {scores[0]} - "
          f"{away_team.team_name} {scores[1]} "
          f"(winner: {winner.team_name})")
    print(f"Total events generated: {len(sim.event_log)}")
    print(f"Notable events: {len(notable_events)}")

    event_log = sim.event_log
    home_team_name = home_team.team_name
    away_team_name = away_team.team_name

    if launch_game_viewer is None:
        print("No game viewer provided by host; simulation only.")
    else:
        print("Launching Professional Game Viewer with real simulation data...")
        launch_game_viewer(event_log, 3600, home_team_name, away_team_name)

    return winner, loser, scores, events, notable_events

def clamp(val, minv, maxv):
    """Clamp a value between minimum and maximum bounds"""
    return min(max(val, minv), maxv)
    return max(minv, min(maxv, val))


def _tier_label(player):
    """User-facing talent tier label for a player (never the numeric overall).

    Muck's directive 2026-10-01: the numeric overall is presentation-hidden
    everywhere; the tier table lives in attribute_composites only.
    """
    try:
        from attribute_composites import talent_tier_for_player
        return talent_tier_for_player(player)
    except Exception:
        return "Decent"


def _tier_sort_value(val):
    """Sort key for a tier cell: tier order (Generational first), with a
    numeric fallback for anything that isn't a tier label."""
    try:
        from attribute_composites import TALENT_TIERS, tier_index
        _tv = str(val).strip().removesuffix(' \u2b50').strip()
        if any(_tv == _name for _name, _lo, _hi in TALENT_TIERS):
            return (0, tier_index(_tv))
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    try:
        return (1, float(str(val).replace('$', '').replace(',', '')))
    except (ValueError, TypeError):
        return (2, str(val).lower())

# --- Advanced Simulation Engine ---


def _pregame_atmosphere(home_team, away_team, is_playoff=False, series_game=1,
                        elimination_game=False, milestone_home=False,
                        ceremony=False, outdoor=False, league=None):
    """Build the crowd state for tonight (arena_atmosphere).

    One dict lookup + arithmetic per game -- no per-tick cost. Returns a
    quiet neutral building on any failure.
    """
    try:
        from arena_atmosphere import pregame_crowd
        from narrative_ledger import active_ledger
        # Rivalry-store heat: the grudge-match boost. The ledger path
        # inside pregame_crowd reads narrative memory; this reads the
        # rivalry system's intensity (playoff wars, declared hate,
        # regional bad blood) -- regular-season games get the same heat
        # the playoff path already passes via series.rivalry_heat.
        _heat = 0.0
        try:
            from reputation_system import get_rivalry_heat
            _riv = getattr(league, "rivalries", None) or []
            _heat = float(get_rivalry_heat(_riv, home_team, away_team)
                          .get("heat", 0.0) or 0.0)
        except Exception:
            _heat = 0.0
        # Wave C (D34/D39): persistent fan sentiment, tonight's fan
        # favourites, and simmering (faced, still-alive) fan hate for the
        # returnees dressing on the visiting side.
        _fs = None
        _favs: list = []
        _hated: list = []
        try:
            from fan_sentiment import get_fan_sentiment
            _fs = get_fan_sentiment(home_team,
                                    getattr(league, "current_date", None))
        except Exception:
            _fs = None
        try:
            from reputation_system import is_fan_favourite, simmering_hate
            for _p in (getattr(home_team, "roster", None) or []):
                try:
                    if is_fan_favourite(home_team, _p):
                        _favs.append(
                            f"{getattr(_p, 'first_name', '')} "
                            f"{getattr(_p, 'last_name', '')}".strip())
                except Exception:
                    continue
            for _h in simmering_hate(
                    getattr(league, "rivalries", None) or [],
                    home_team, away_team):
                try:
                    _hated.append(_h.get("player_name", ""))
                except Exception:
                    continue
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        return pregame_crowd(
            home_team, away_team, ledger=active_ledger(),
            is_playoff=is_playoff, series_game=series_game,
            elimination_game=elimination_game,
            milestone_home=milestone_home, ceremony=ceremony,
            outdoor=outdoor, rivalry_heat=_heat,
            fan_sentiment=_fs, fan_fav_names=_favs,
            hated_returnee_names=_hated)
    except Exception:
        return {"energy": 50.0, "mood": 30.0, "drivers": [],
                "big_game": False}



# --- Main GUI Application ---
def qol_confirm(parent, title, message, confirm_text="Confirm", cancel_text="Cancel"):
    """Small modern confirm dialog in the charcoal/teal theme.

    Returns True when the user confirms, False otherwise.
    """
    result = {'ok': False}
    dlg = InGamePopup(parent)
    dlg.title(title)
    dlg.transient(parent)
    dlg.resizable(False, False)
    dlg.configure(bg='#0e0e11')
    try:
        dlg.grab_set()
    except tk.TclError:
        _log.debug("suppressed exception", exc_info=True)

    def _close(ok):
        result['ok'] = ok
        try:
            dlg.grab_release()
        except tk.TclError:
            _log.debug("suppressed exception", exc_info=True)
        dlg.destroy()

    tk.Label(dlg, text=title, bg='#0e0e11', fg='#ffffff',
             font=('Segoe UI', 12, 'bold')).pack(anchor='w', padx=18, pady=(16, 6))
    tk.Label(dlg, text=message, bg='#0e0e11', fg='#a1a1aa',
             font=('Segoe UI', 10), wraplength=380, justify='left'
             ).pack(anchor='w', padx=18, pady=(0, 14))

    btn_frame = tk.Frame(dlg, bg='#0e0e11')
    btn_frame.pack(fill='x', padx=18, pady=(0, 16))
    tk.Button(btn_frame, text=cancel_text, command=lambda: _close(False),
              bg='#1e1e24', fg='#ffffff', activebackground='#2a2a32',
              activeforeground='#ffffff', relief='flat', padx=18, pady=8,
              font=('Segoe UI', 10)).pack(side='right')
    tk.Button(btn_frame, text=confirm_text, command=lambda: _close(True),
              bg='#3B82F6', fg='#0e0e11', activebackground='#2563EB',
              activeforeground='#0e0e11', relief='flat', padx=18, pady=8,
              font=('Segoe UI', 10, 'bold')).pack(side='right', padx=(0, 10))

    dlg.bind('<Escape>', lambda e: _close(False))
    dlg.bind('<Return>', lambda e: _close(True))
    dlg._qol_escape_close = lambda: _close(False)

    # Center over the parent window.
    try:
        dlg.update_idletasks()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        dw, dh = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = px + max(0, (pw - dw) // 2)
        y = py + max(0, (ph - dh) // 3)
        dlg.geometry(f"+{x}+{y}")
    except tk.TclError:
        _log.debug("suppressed exception", exc_info=True)
    dlg.wait_window()
    return result['ok']


def _mix_hex(a, b, t=0.5):
    """Blend two hex colors; t=0 -> a, t=1 -> b. Never raises."""
    try:
        ha, hb = a.lstrip("#"), b.lstrip("#")
        ra, ga, ba = (int(ha[i:i + 2], 16) for i in (0, 2, 4))
        rb, gb, bb = (int(hb[i:i + 2], 16) for i in (0, 2, 4))
        return "#%02x%02x%02x" % (
            int(ra + (rb - ra) * t), int(ga + (gb - ga) * t), int(ba + (bb - ba) * t))
    except Exception:
        return a




# Tactics x home-ice interaction (parity 2026-09-29, lightweight only): in
# the event sim, rush hockey's extra shot volume interacts with home-ice
# edges (last change, crowd) so the HOME side converts the extra chances
# at a higher rate -- the away team's rush boost is partly eaten. The
# lightweight applies tactic boosts per-team additively and misses this
# emergent effect; it is modeled as a small dampener on the AWAY tactic
# multiplier, firing only when the away team commits to an offensive
# even-strength tactic (generated clubs all play "Balanced", so ordinary
# baselines and trap games are exactly 1.0). Calibrated so the rush-vs-rush
# AWAY response matches the event sim (~+0.11 goals/game); the home-ice factor
# is the existing +0.05 lightweight strength edge. (Tuning review.)
#
# PARKED 2026-09-30 (caleb-integration): re-measured on Caleb's new tree
# (post-eb5101b talent-gradient restepening). The event sim's rush-vs-rush
# response is now home +0.43 / AWAY +0.61 -- the away side benefits MORE,
# the home-favoring interaction this dampener modeled no longer exists.
# K=0.0 disables it; the lightweight's natural rush response (~+0.54 away)
# now matches the event sim within tolerance. If Caleb's engine reverts to
# home-favoring rush dynamics, restore K=1000.0.
_RUSH_X_HOME_ICE_K = 0.0
_HOME_ICE_EDGE = 0.05


# Gating slice 4, Job 2B (Phase 4): the continue-blockers card is a
# non-modal ask_card (Eastside grammar). Dismiss = defer: the blockers
# persist until resolved and the top-nav pill re-reads the live continue
# state. The named resolver below answers post-load re-presents by
# blocker id against freshly recomputed blockers; the app reference is
# kept module-side (same pattern as staff_management_window._chain_app).






def _continue_blockers_answer(session_id, dialog_id, value, **kwargs):
    """DIALOG_RESOLVERS['continue_blockers_answer']: the non-modal
    continue-blockers card answered on a post-load re-present (the live
    callback is gone). value is a blocker id (or '__close__'). Recomputes
    the blockers live, runs the matching jump action, refreshes the pill.
    Never raises."""
    try:
        app = _blockers_app()
        if app is None or value == "__close__":
            return False
        try:
            _label, _live = app.get_continue_state()
        except Exception:
            return False
        for _b in _live or []:
            if _b.get("id") == value:
                _act = _b.get("action")
                if _act:
                    try:
                        _act[1]()
                    except Exception:
                        _log.debug("suppressed in _continue_blockers_answer", exc_info=True)
                break
        try:
            app.refresh_next_day_button()
        except Exception:
            _log.debug("suppressed in _continue_blockers_answer", exc_info=True)
        return True
    except Exception:
        return False


try:
    _blockers_reg_resolver = importlib.import_module("popup_system").register_dialog_resolver
    _blockers_reg_resolver("continue_blockers_answer",
                           _continue_blockers_answer)
except Exception:
    _log.debug("continue-blockers resolver registration failed",
               exc_info=True)


# -- Gating T2-Phase 3: playoffs-mode choice (end_of_season) ------------
# Yes opens the interactive bracket; No quick-sims the tournament
# headless and rolls to the offseason. Dismiss = defer (re-asked on the
# next end_of_season entry; the guard below keeps it honest). The answer
# survives save/load via resolver_args (season_year); a stale answer
# (season already advanced or playoffs complete) is a no-op.
_PLAYOFFS_MODE_APP = None


def _set_playoffs_mode_app(app):
    global _PLAYOFFS_MODE_APP
    _PLAYOFFS_MODE_APP = app


def _playoffs_mode_answer(session_id, dialog_id, value, **kwargs):
    """DIALOG_RESOLVERS['playoffs_mode_answer']."""
    try:
        app = _PLAYOFFS_MODE_APP
        if app is None:
            return False
        league = getattr(app, "league", None)
        if league is None:
            return False
        if str(getattr(league, "season_year", "")) != str(
                kwargs.get("season_year", "")):
            return False  # stale: season already advanced
        if app._playoffs_complete():
            return False  # already decided
        if value:
            # Dev 2 (Priority 1 bug #1): generate the bracket BEFORE the
            # screen opens. Tk's PlayoffView self-generates on open, but
            # the native PlayoffsScreen only READS league.playoff_bracket --
            # a "Yes" with no bracket generated reopened an empty screen
            # forever (the soft-lock survived the ask_card fix on the
            # interactive path). Generating in the shared resolver fixes
            # every UI at the source; Tk's view simply reuses the league
            # bracket it finds.
            try:
                app._ensure_playoff_bracket()
            except Exception:
                _log.debug("suppressed in _playoffs_mode_answer", exc_info=True)
            app.open_playoffs_window()
        else:
            # Quick-Sim: decide the tournament with the hardened headless
            # sim (per-game try/except + attempt caps + force-complete),
            # then roll to the offseason only if a champion was crowned.
            # The gate lives in _quick_sim_playoffs_to_offseason: a
            # poisoned game sim can never silently abort the postseason
            # into a blank-champion offseason.
            app._quick_sim_playoffs_to_offseason()
        return True
    except Exception:
        return False

