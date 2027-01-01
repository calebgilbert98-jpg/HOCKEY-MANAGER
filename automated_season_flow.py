# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
# automated_season_flow.py
# Automated Season Flow System for Hockey Manager
# Provides intelligent season progression and milestone detection

import importlib  # R18 deferred Tk-module imports
from datetime import date, timedelta
from enum import Enum
from dataclasses import dataclass
from typing import (List, Optional, Callable)

class SeasonPhase(Enum):
    """Different phases of the hockey season"""
    PRE_SEASON = "Pre-Season"
    REGULAR_SEASON = "Regular Season"  
    TRADE_DEADLINE = "Trade Deadline Period"
    PLAYOFF_PUSH = "Playoff Push"
    PLAYOFFS = "Playoffs"
    DRAFT_LOTTERY = "Draft Lottery"
    ENTRY_DRAFT = "Entry Draft"
    FREE_AGENCY = "Free Agency"
    OFF_SEASON = "Off-Season"

class AutoAdvanceMode(Enum):
    """Different auto-advance modes"""
    MANUAL = "Manual"           # User clicks continue for each day
    AUTO_NON_GAME = "Auto Non-User-Game Days"  # Auto-advance through days with no user-team game
    AUTO_TO_NEXT_GAME = "Auto to Next Game"  # Auto-advance to next user team game
    AUTO_TO_MILESTONE = "Auto to Milestone"  # Auto-advance to next major milestone
    FULL_AUTO = "Full Automation"  # Fully automated season

@dataclass
class SeasonMilestone:
    """Represents an important date in the season"""
    date: date
    name: str
    phase: SeasonPhase
    description: str
    action: Optional[Callable] = None
    is_critical: bool = False  # Requires user attention

@dataclass
class AutomationSettings:
    """Settings for automated season progression.

    Only mode / pause_at_milestones / pause_at_user_games /
    days_per_second are read (should_auto_advance + the loop).
    simulate_away_games, show_game_viewer_for_home/away and
    auto_skip_offseason were never wired to anything -- the settings
    UI no longer offers them; the fields stay for save compat.
    """
    mode: AutoAdvanceMode = AutoAdvanceMode.MANUAL
    simulate_away_games: bool = True  # legacy, unread
    show_game_viewer_for_home: bool = True  # legacy, unread
    show_game_viewer_for_away: bool = False  # legacy, unread
    pause_at_milestones: bool = True
    pause_at_user_games: bool = True
    auto_skip_offseason: bool = False  # legacy, unread
    days_per_second: float = 1.0  # Speed of automation


def _derived_trade_deadline_date(year, game_manager=None):
    """Trade-deadline milestone date: derived from the schedule (40 days
    before the last regular-season game); Mar 8 fallback. Never raises.
    """
    try:
        from trade_deadline_manager import trade_deadline_date as _tdd
        league = getattr(game_manager, "league", None)
        return _tdd(league, deadline_year=year + 1)
    except Exception:
        return date(year + 1, 3, 8)


class DayAdvanceController:
    """Cooperative, main-thread cancellable day advance (parity #6).

    Thread-safety audit (2026-12-23): HockeyManagerGUI.simulate_day
    interleaves Tk calls (continue feedback/overlay, game-day bundle,
    dashboard refresh, after_idle) with irreversible game-state
    mutations (daily maintenance, game sims, injuries, AI decisions,
    date advance, MP checkpoint/broadcast). Tk is not thread-safe and
    there is no snapshot/rollback of a partially-simmed day, so running
    it on a worker thread -- or pretending Cancel undoes completed
    phases -- would be unsafe/fake.

    Instead the day body is a generator that yields a label BEFORE each
    phase. This controller drives it synchronously on the caller's
    (main) thread, pumping UI events between phases via ``pump`` so a
    Cancel click / Esc is actually delivered. Cancel parks the
    generator at the next checkpoint: completed phases stay completed
    (they are real, recorded state), remaining phases have not run, and
    the next Continue resumes the SAME generator -- no phase ever runs
    twice and the date advances exactly once. A phase already running
    (e.g. simming today's games) finishes first; the UI labels the
    button accordingly ("Cancel after this phase").

    Pure logic, no Tk imports: headless-testable (qa_day_cancel.py).
    """

    def __init__(self):
        self._gen = None          # parked/running phase generator
        self._cancel_requested = False
        self.running = False
        self.next_phase = None    # label of phase cancel would stop before
        self.completed_phases = []

    @property
    def parked(self):
        """A cancelled day is waiting to be resumed by Continue."""
        return self._gen is not None and not self.running

    def request_cancel(self):
        """Ask the running advance to stop at its next checkpoint.

        Returns True only when an advance is actually running (a cancel
        with nothing running is a no-op, never a queued surprise)."""
        if not self.running or self._gen is None:
            return False
        self._cancel_requested = True
        return True

    def discard(self):
        """Drop a parked day without resuming (e.g. a save was loaded;
        the parked frame references pre-load objects). Closes the
        generator so its finally blocks run. Returns True if dropped."""
        gen, self._gen = self._gen, None
        self._cancel_requested = False
        self.next_phase = None
        self.completed_phases = []
        if gen is None:
            return False
        try:
            gen.close()
        except Exception:
            pass
        return True

    def run(self, gen_factory, pump=None, on_phase=None):
        """Drive the day to completion or to a cancel checkpoint.

        ``gen_factory`` is called only when no parked day exists.
        ``pump`` (optional) is called between phases to deliver UI
        events; ``on_phase(label)`` fires as each phase starts.
        Returns "completed", "cancelled", or "busy" (re-entrant call
        while a day is already running -- e.g. a Continue click
        delivered by the event pump). Exceptions propagate after
        clearing state, matching the old synchronous simulate_day.
        """
        if self.running:
            return "busy"
        if self._gen is None:
            self._gen = gen_factory()
            self.completed_phases = []
        self._cancel_requested = False
        self.running = True
        try:
            while True:
                if pump is not None:
                    pump()
                if self._cancel_requested:
                    return "cancelled"
                try:
                    label = next(self._gen)
                except StopIteration:
                    if self.next_phase is not None:
                        self.completed_phases.append(self.next_phase)
                    self._gen = None
                    self.next_phase = None
                    return "completed"
                # The generator yielded BEFORE running `label`'s phase;
                # the phase itself runs on the next next() call, so
                # record it as completed only once we advance past it.
                if self.next_phase is not None:
                    self.completed_phases.append(self.next_phase)
                self.next_phase = label
                if on_phase is not None:
                    on_phase(label)
                if pump is not None:
                    pump()
                if self._cancel_requested:
                    return "cancelled"
        except BaseException:
            # A crashed day must not leave a resumable half-frame:
            # the old code propagated with feedback restored by its
            # finally; mirror that by dropping the generator.
            gen, self._gen = self._gen, None
            self.next_phase = None
            if gen is not None:
                try:
                    gen.close()
                except Exception:
                    pass
            raise
        finally:
            self.running = False
            self._cancel_requested = False


def _inbox_messages(game):
    """User-club inbox messages, wrapper/GM agnostic. Never raises."""
    try:
        gm = getattr(game, "game_manager", None) or game
        team = getattr(gm, "user_team", None) or getattr(
            game, "user_team", None)
        inbox = getattr(team, "inbox", None)
        return list(getattr(inbox, "messages", None) or [])
    except Exception:
        return []


def _is_important_email(m):
    """Mail auto-advance must stop for: flagged important/urgent,
    needs a response, or high priority. Archived mail never stops."""
    try:
        if getattr(m, "is_archived", False) or getattr(m, "archived", False):
            return False
        if (getattr(m, "is_important", False)
                or getattr(m, "is_urgent", False)
                or getattr(m, "requires_response", False)):
            return True
        return int(getattr(m, "priority", 1) or 1) >= 3
    except Exception:
        return False


def important_inbox_ids(game):
    """Ids of currently-important mail (snapshot at automation start,
    so pre-existing mail does not stop a fresh run instantly)."""
    out = set()
    for m in _inbox_messages(game):
        if _is_important_email(m):
            out.add(getattr(m, "id", None) or id(m))
    return out


def new_important_emails(game, seen_ids):
    """Important mail that arrived since ``seen_ids`` was snapshotted.
    Returns subject strings (for the stop reason)."""
    seen = seen_ids or set()
    out = []
    for m in _inbox_messages(game):
        mid = getattr(m, "id", None) or id(m)
        if mid not in seen and _is_important_email(m):
            out.append(str(getattr(m, "subject", "") or "Important email"))
    return out


class AutomatedSeasonFlow:
    """Manages automated season progression and milestone detection"""
    
    def __init__(self, game_manager):
        self.game_manager = game_manager
        self.settings = AutomationSettings()
        # Seed from the game date, not a hardcoded Regular Season:
        # a fresh career opens 2026-09-15 (pre-season), and the old
        # seed made the first refresh print a bogus phase change.
        self.current_phase = self.phase_for_date(
            getattr(game_manager, "current_date", None))
        self.milestones = []
        self.automation_active = False
        self.callbacks = {}
        # Optional zero-arg hook fired on start/stop (incl. the
        # critical-milestone auto-pause) so the GUI can repaint its
        # Season Flow pill / panel buttons. Set by the GUI owner.
        self.on_state_change = None
        
        self._paused_on = None
        # Initialize season milestones
        self._setup_season_milestones()
        
    def _last_regular_day(self, year):
        """The last regular-season date on the schedule."""
        days = [g.get("date") for g in getattr(
                    getattr(self.game_manager, "league", None),
                    "schedule", None) or []
                if isinstance(g, dict) and not g.get("preseason")
                and not g.get("playoff")]
        return max((d for d in days if d and d.year == year + 1),
                   default=date(year + 1, 4, 15))

    def refresh_milestones(self):
        """Rebuild the dates once the league moves on to a new season."""
        year = getattr(getattr(self.game_manager, "league", None),
                       "season_year", None)
        if year != getattr(self, "_milestone_year", year):
            self._setup_season_milestones()

    def _setup_season_milestones(self):
        """Setup the key dates and milestones for the season"""
        if hasattr(self.game_manager, 'league') and hasattr(self.game_manager.league, 'season_year'):
            year = self.game_manager.league.season_year
        else:
            year = self.game_manager.current_date.year
            
        self._milestone_year = year
        # Clear existing milestones
        self.milestones = []
        
        # Regular Season Milestones
        self.milestones.extend([
            SeasonMilestone(
                date=date(year, 11, 1),
                name="November Check-in",
                phase=SeasonPhase.REGULAR_SEASON,
                description="Early season assessment - team performance review",
                action=self._november_checkin
            ),
            SeasonMilestone(
                date=date(year, 12, 25),
                name="Christmas Break",
                phase=SeasonPhase.REGULAR_SEASON,
                description="Holiday break - roster freeze period",
                action=self._christmas_break
            ),
            SeasonMilestone(
                date=date(year + 1, 1, 1),
                name="New Year",
                phase=SeasonPhase.REGULAR_SEASON,
                description="New Year - second half of season begins",
                action=self._new_year_milestone
            ),
            SeasonMilestone(
                date=date(year + 1, 2, 1),
                name="February Push",
                phase=SeasonPhase.TRADE_DEADLINE,
                description="Trade deadline approaches - decision time",
                action=self._february_push
            ),
            SeasonMilestone(
                date=_derived_trade_deadline_date(
                    year, getattr(self, "game_manager", None)),
                name="Trade Deadline", 
                phase=SeasonPhase.TRADE_DEADLINE,
                description="NHL Trade Deadline - final day for trades",
                action=self._trade_deadline,
                is_critical=True
            ),
            SeasonMilestone(
                date=date(year + 1, 4, 1),
                name="Playoff Push",
                phase=SeasonPhase.PLAYOFF_PUSH,
                description="Final stretch - playoff positioning critical",
                action=self._playoff_push
            ),
            SeasonMilestone(
                date=self._last_regular_day(year),
                name="Regular Season End",
                phase=SeasonPhase.PLAYOFFS,
                description="Regular season complete - playoff seeding finalized",
                action=self._regular_season_end,
                is_critical=True
            ),
            SeasonMilestone(
                date=date(year + 1, 6, 1),
                name="Stanley Cup Finals",
                phase=SeasonPhase.PLAYOFFS,
                description="Stanley Cup Finals begin",
                action=self._stanley_cup_finals
            ),
            SeasonMilestone(
                date=date(year + 1, 6, 23),
                name="NHL Entry Draft",
                phase=SeasonPhase.ENTRY_DRAFT,
                description="Annual NHL Entry Draft",
                action=self._entry_draft,
                is_critical=True
            ),
            SeasonMilestone(
                date=date(year + 1, 7, 1),
                name="Free Agency Opens",
                phase=SeasonPhase.FREE_AGENCY,
                description="Unrestricted Free Agency period begins",
                action=self._free_agency_opens,
                is_critical=True
            ),
            SeasonMilestone(
                date=date(year + 1, 9, 1),
                name="Training Camp",
                phase=SeasonPhase.PRE_SEASON,
                description="Training camps open - new season preparation",
                action=self._training_camp_opens
            ),
            SeasonMilestone(
                date=date(year + 1, 10, 1),
                name="New Season Begins",
                phase=SeasonPhase.REGULAR_SEASON,
                description="New NHL season begins",
                action=self._new_season_begins,
                is_critical=True
            )
        ])
        
        # Sort milestones by date
        self.milestones.sort(key=lambda m: m.date)
        
    @staticmethod
    def phase_for_date(current_date, deadline=None):
        """Pure date -> phase classification. No mutation, no print:
        UI refresh reads through this; only update_season_phase()
        (automation advance) commits a change. September is
        Pre-Season (training camp milestone Sep 1, season Oct 1) --
        it used to classify Off-Season, so merely visiting Season
        Flow on 2026-09-15 mutated Regular -> Off-Season. May and
        early June are Playoffs, not Off-Season."""
        if current_date is None:
            return SeasonPhase.REGULAR_SEASON
        m, d = current_date.month, current_date.day
        if m == 9:
            return SeasonPhase.PRE_SEASON
        if m >= 10 or m <= 4:
            if m == 3:
                return SeasonPhase.TRADE_DEADLINE if deadline is None \
                    or current_date <= deadline else SeasonPhase.PLAYOFF_PUSH
            if m == 4 and d >= 15:
                return SeasonPhase.PLAYOFFS
            return SeasonPhase.REGULAR_SEASON
        if m == 5 or (m == 6 and d < 20):
            return SeasonPhase.PLAYOFFS
        if m == 6:
            return SeasonPhase.ENTRY_DRAFT
        if m == 7:
            return SeasonPhase.FREE_AGENCY
        return SeasonPhase.OFF_SEASON  # August

    def display_phase(self):
        """Current phase for display. Pure read -- refresh() must
        never mutate phase or fire phase-change hooks."""
        today = getattr(self.game_manager, "current_date", None)
        return self.phase_for_date(today, today and _derived_trade_deadline_date(
            today.year - 1, self.game_manager))

    def update_season_phase(self):
        """Commit the date-derived phase (automation advance only)."""
        old_phase = self.current_phase
        self.current_phase = self.display_phase()
        if old_phase != self.current_phase:
            self._on_phase_change(old_phase, self.current_phase)
        return self.current_phase
        
    def check_upcoming_milestones(self, days_ahead=7) -> List[SeasonMilestone]:
        """Check for upcoming milestones within the next X days"""
        current_date = self.game_manager.current_date
        future_date = current_date + timedelta(days=days_ahead)
        
        upcoming = []
        for milestone in self.milestones:
            if current_date <= milestone.date <= future_date:
                upcoming.append(milestone)
                
        return upcoming
        
    def get_next_milestone(self) -> Optional[SeasonMilestone]:
        """Get the next upcoming milestone"""
        current_date = self.game_manager.current_date
        
        for milestone in self.milestones:
            if milestone.date > current_date:
                return milestone
                
        return None
        
    def should_auto_advance(self) -> bool:
        """Determine if we should automatically advance to the next day"""
        if self.settings.mode == AutoAdvanceMode.MANUAL:
            return False
            
        current_date = self.game_manager.current_date
        
        # Check for upcoming critical milestones
        if self.settings.pause_at_milestones:
            # Stop on the day itself, once: going on from there is the
            # person's answer.
            due = [m.name for m in self.check_upcoming_milestones(0)
                   if m.is_critical]
            if due and self._paused_on != current_date:
                self._paused_on = current_date
                return False
                
        # Check for user team games
        if self.settings.pause_at_user_games:
            todays_games = self._get_todays_games()
            user_team_games = [g for g in todays_games if self._is_user_team_game(g)]
            if user_team_games:
                return False
                
        # Check mode-specific logic
        if self.settings.mode == AutoAdvanceMode.AUTO_NON_GAME:
            # Advance only on days the user team doesn't play. The
            # old check (no league games at all today) almost never
            # fired in-season, so the mode sat still. Other teams'
            # games sim with the day; the user game day is the stop.
            todays_games = self._get_todays_games()
            return not any(self._is_user_team_game(g)
                           for g in todays_games)
            
        elif self.settings.mode == AutoAdvanceMode.AUTO_TO_NEXT_GAME:
            # Keep advancing until we hit a user team game
            upcoming_user_games = self._get_upcoming_user_games(14)  # Look 2 weeks ahead
            return len(upcoming_user_games) > 0
            
        elif self.settings.mode == AutoAdvanceMode.AUTO_TO_MILESTONE:
            # Keep advancing until we hit a milestone
            next_milestone = self.get_next_milestone()
            return next_milestone is not None
            
        elif self.settings.mode == AutoAdvanceMode.FULL_AUTO:
            return True
            
        return False
        
    def _notify_state_change(self):
        hook = getattr(self, "on_state_change", None)
        if callable(hook):
            try:
                hook()
            except Exception:
                pass

    def start_automation(self):
        """Start automated season progression"""
        if self.automation_active:
            return

        self.automation_active = True
        self._notify_state_change()
        self._automation_loop()

    def stop_automation(self):
        """Stop automated season progression"""
        was_active = self.automation_active
        self.automation_active = False
        if was_active:
            self._notify_state_change()
        
    def _automation_loop(self):
        """Main automation loop - runs continuously when automation is active"""
        if not self.automation_active:
            return
            
        try:
            # Check if we should advance
            if self.should_auto_advance():
                # Simulate the day
                self.game_manager._bulk_simming = True
                try:
                    self.game_manager.simulate_day()
                finally:
                    self.game_manager._bulk_simming = False
                # Cancelled mid-day: the day is parked for a manual
                # Continue. Automation must not keep driving (it would
                # resume the parked day, defeating the cancel).
                _parked = getattr(self.game_manager,
                                  "day_advance_parked", None)
                if callable(_parked) and _parked():
                    self.stop_automation()
                    return
                
                # Update phase
                self.update_season_phase()
                
                # Check for milestones
                self._check_milestone_triggers()
                
            # Schedule next check based on speed setting
            delay_ms = int(1000 / self.settings.days_per_second)
            self.game_manager.after(delay_ms, self._automation_loop)
            
        except Exception as e:
            print(f"Error in automation loop: {e}")
            self.stop_automation()
            
    def _get_todays_games(self):
        """Get all games scheduled for today"""
        current_date = self.game_manager.current_date
        todays = []
        for game in self.game_manager.league.schedule:
            if isinstance(game, dict):
                game_date = game.get('date')
            elif isinstance(game, (tuple, list)) and len(game) >= 1:
                game_date = game[0]
            else:
                continue
            if game_date == current_date:
                todays.append(game)
        return todays
        
    def _get_upcoming_user_games(self, days_ahead=14):
        """Get upcoming user team games within X days"""
        current_date = self.game_manager.current_date
        future_date = current_date + timedelta(days=days_ahead)
        
        user_games = []
        for game in self.game_manager.league.schedule:
            if isinstance(game, dict):
                game_date = game.get('date')
                home_team = game.get('home_team')
                away_team = game.get('away_team')
            elif isinstance(game, (tuple, list)) and len(game) >= 3:
                game_date, home_team, away_team = game[0], game[1], game[2]
            else:
                continue
            if game_date is not None and current_date < game_date <= future_date:
                if self._is_user_team_game(game):
                    user_games.append(game)
                    
        return user_games
        
    def _is_user_team_game(self, game):
        """Check if a game involves the user team"""
        if isinstance(game, dict):
            home_team, away_team = game.get('home_team'), game.get('away_team')
        elif isinstance(game, (tuple, list)) and len(game) >= 3:
            home_team, away_team = game[1], game[2]
        else:
            return False
        user_team = getattr(self.game_manager, 'user_team', None)
        
        if not user_team:
            return False

        user_name = getattr(user_team, 'team_name', user_team)
        for team in (home_team, away_team):
            if team == user_team:
                return True
            if getattr(team, 'team_name', team) == user_name:
                return True
        return False
        
    def _check_milestone_triggers(self):
        """Check if any milestones should be triggered today"""
        current_date = self.game_manager.current_date
        
        for milestone in self.milestones:
            if milestone.date == current_date:
                self._trigger_milestone(milestone)
                
    def _trigger_milestone(self, milestone):
        """Trigger a milestone event"""
        print(f"🎯 MILESTONE: {milestone.name}")
        print(f"📅 Date: {milestone.date}")
        print(f"📝 Description: {milestone.description}")
        
        # Execute milestone action if available
        if milestone.action:
            try:
                milestone.action()
            except Exception as e:
                print(f"Error executing milestone action: {e}")
                
        # Pause automation for critical milestones
        if milestone.is_critical and self.automation_active:
            self.stop_automation()
            self._show_milestone_notification(milestone)
            
    def _show_milestone_notification(self, milestone):
        """Show notification for important milestones"""
        try:
            messagebox = importlib.import_module("popup_system").messagebox
            
            messagebox.showinfo(
                f"Season Milestone: {milestone.name}",
                f"📅 {milestone.date.strftime('%B %d, %Y')}\n\n"
                f"🏒 {milestone.description}\n\n"
                f"The automated season progression has been paused.\n"
                f"Review the situation and continue when ready."
            )
            
        except Exception as e:
            print(f"Error showing milestone notification: {e}")
            
    def _on_phase_change(self, old_phase, new_phase):
        """Handle season phase changes"""
        print(f"📈 SEASON PHASE CHANGE: {old_phase.value} → {new_phase.value}")
        
        # Add phase-specific logic here
        if new_phase == SeasonPhase.TRADE_DEADLINE:
            self._enter_trade_deadline_period()
        elif new_phase == SeasonPhase.PLAYOFFS:
            self._enter_playoffs()
        elif new_phase == SeasonPhase.FREE_AGENCY:
            self._enter_free_agency()
            
    # Milestone Action Methods
    def _november_checkin(self):
        """November season assessment"""
        # Analyze team performance and generate reports
        print("📊 November Check-in: Evaluating team performance...")
        
    def _christmas_break(self):
        """Christmas holiday break"""
        print("🎄 Christmas Break: Holiday roster freeze in effect...")
        
    def _new_year_milestone(self):
        """New Year milestone"""
        print("🎊 Happy New Year! Second half of season begins...")
        
    def _february_push(self):
        """February trade deadline approach"""
        print("📈 February Push: Trade deadline approaches, teams making moves...")
        
    def _trade_deadline(self):
        """Trade deadline day"""
        print("⏰ TRADE DEADLINE: Final day for trades!")
        
    def _playoff_push(self):
        """Final playoff push"""
        print("🏒 Playoff Push: Every game matters now!")
        
    def _regular_season_end(self):
        """Regular season completion"""
        print("🏁 Regular Season Complete: Playoff seeding finalized!")
        
    def _stanley_cup_finals(self):
        """Stanley Cup Finals"""
        print("🏆 Stanley Cup Finals: The ultimate prize awaits!")
        
    def _entry_draft(self):
        """Entry draft day.

        In auto-advance/headless seasons nobody opens the war-room UI, so
        the draft class would sit orphaned forever. Conduct it through the
        shared headless conductor (same pick logic as the war room's AI) --
        unless the draft was already conducted this year (interactive war
        room or an earlier tick), in which case this is a no-op.
        """
        print("📋 Entry Draft: Building the future!")
        try:
            league = getattr(getattr(self, "game_manager", None), "league", None)
            if league is None:
                return
            year = getattr(league, 'draft_prospects_year', None) \
                or getattr(league, 'season_year', None)
            from draft_night import conduct_entry_draft
            picks = conduct_entry_draft(
                league, year, app=getattr(self, "game_manager", None))
            if picks:
                print(f"📋 Entry Draft: {len(picks)} picks conducted "
                      f"(headless).")
        except Exception as _e:
            print(f"📋 Entry Draft: headless draft failed (non-fatal): {_e}")
        
    def _free_agency_opens(self):
        """Free agency period begins"""
        print("💰 Free Agency Opens: Player movement begins!")
        
    def _training_camp_opens(self):
        """Training camps open"""
        print("🏒 Training Camps Open: New season preparation begins!")
        # Pre-season coach expectations meeting (yearly re-arm): the user
        # club arms its season meeting; every AI club resolves immediately.
        # Guarded: a meeting failure must never break season automation.
        try:
            from coach_season_meeting import on_training_camp
            on_training_camp(getattr(self, "game_manager", None))
        except Exception:
            pass
        
    def _new_season_begins(self):
        """New season starts"""
        print("🚀 New Season Begins: Fresh start for all teams!")
        
    def _enter_trade_deadline_period(self):
        """Enter trade deadline period"""
        print("📈 Entering Trade Deadline Period...")
        
    def _enter_playoffs(self):
        """Enter playoff period"""
        print("🏒 Playoffs Begin!")
        
    def _enter_free_agency(self):
        """Enter free agency period"""
        print("💰 Free Agency Period Active!")

# Utility functions for integration with main game
def get_season_phase_color(phase: SeasonPhase) -> str:
    """Get color code for season phase"""
    colors = {
        SeasonPhase.PRE_SEASON: "#4CAF50",      # Green
        SeasonPhase.REGULAR_SEASON: "#2196F3",  # Blue  
        SeasonPhase.TRADE_DEADLINE: "#FF9800",  # Orange
        SeasonPhase.PLAYOFF_PUSH: "#FF5722",    # Deep Orange
        SeasonPhase.PLAYOFFS: "#9C27B0",        # Purple
        SeasonPhase.DRAFT_LOTTERY: "#607D8B",   # Blue Grey
        SeasonPhase.ENTRY_DRAFT: "#795548",     # Brown
        SeasonPhase.FREE_AGENCY: "#009688",     # Teal
        SeasonPhase.OFF_SEASON: "#757575",      # Grey
    }
    return colors.get(phase, "#000000")

def format_days_until_milestone(milestone: SeasonMilestone, current_date: date) -> str:
    """Format days until milestone for display"""
    days = (milestone.date - current_date).days
    
    if days == 0:
        return "Today"
    elif days == 1:
        return "Tomorrow"
    elif days < 7:
        return f"{days} days"
    elif days < 30:
        weeks = days // 7
        return f"{weeks} week{'s' if weeks != 1 else ''}"
    else:
        months = days // 30
        return f"{months} month{'s' if months != 1 else ''}"
