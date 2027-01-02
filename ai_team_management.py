# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""AI team management: how CPU clubs pick a strategy, trade and sign."""

import importlib  # R18 deferred Tk-module imports
import logging
import random
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple, Any
from enum import Enum
from datetime import date, timedelta
from game_classes import Player, Team, PlayerPosition, Contract, StaffRole, is_human_managed
from salary_cap_system import SalaryCapSystem, DEFAULT_CAP

from ai_gm_identity import (
    GMIdentity, GMJobSecurity, gm_identity_from_staff, update_job_security,
    compute_risk_appetite, signing_urgency, expectation_from_strength,
    league_relative_expectation,
)

_logger = logging.getLogger(__name__)


def _counts_active(p) -> bool:
    """Counts toward the 23-man active roster (roster_limits semantics):
    active contract, not an emergency filler, not on waivers, not IR/LTIR.
    Demotion/floor-fullness decisions must use this, not raw list length:
    raw len(roster) incl. IR/fillers made floor signings bail on clubs
    with open active slots, and worst-player demotions picked ~58-ovr
    fillers/IR bodies (filler_off_nhl_roster + ahl_over_hard inflow)."""
    try:
        c = getattr(p, "contract", None)
        return (c is not None
                and int(getattr(c, "years_remaining", 0) or 0) > 0
                and not bool(getattr(p, "emergency_filler", False))
                and not bool(getattr(p, "on_waivers", False))
                and str(getattr(p, "ir_status", "None") or "None")
                not in ("IR", "LTIR"))
    except Exception:
        return False


def _active_count(team) -> int:
    try:
        import roster_limits as _rl
        return _rl.active_roster_count(team)
    except Exception:
        return sum(1 for p in (getattr(team, "roster", None) or [])
                   if _counts_active(p))


def _remove_identity(lst, player) -> bool:
    """Identity removal (roster_limits.remove_player_identity):
    `lst.remove(player)` pays Player.__eq__ per element on the
    ~1,200-man FA pool inside per-signing loops."""
    try:
        import roster_limits as _rl
        return _rl.remove_player_identity(lst, player)
    except Exception:
        try:
            lst.remove(player)
            return True
        except Exception:
            return False


def _contains_identity(lst, player) -> bool:
    try:
        import roster_limits as _rl
        return _rl.contains_player_identity(lst, player)
    except Exception:
        return player in (lst or [])


def _live_bid_ids(league):
    """Player ids with a live UFA consideration bid. Instant-signing
    paths (floor/depth/BPA) refuse these: signing one out from under
    an open window preempts every bidder, human included."""
    try:
        import roster_limits as _rl
        return _rl.live_ufa_consideration_ids(league)
    except Exception:
        return set()


class ManagementPriority(Enum):
    """AI management priorities"""
    REBUILD = "rebuild"
    CONTEND = "contend"
    MAINTAIN = "maintain"
    DEVELOP = "develop"


class TradePreference(Enum):
    """Trade willingness levels"""
    AGGRESSIVE = "aggressive"
    MODERATE = "moderate"
    CONSERVATIVE = "conservative"
    INACTIVE = "inactive"


@dataclass
class TeamStrategy:
    """AI team management strategy"""
    priority: ManagementPriority
    trade_preference: TradePreference
    budget_limit: int
    min_roster_age: int
    max_roster_age: int
    position_needs: List[PlayerPosition]
    salary_cap_tolerance: float  # 0.0 to 1.0
    
    # Strategic preferences
    prefer_youth: bool
    prefer_experience: bool
    risk_tolerance: float  # 0.0 to 1.0
    
    # Trading preferences
    will_trade_picks: bool
    will_trade_prospects: bool
    rebuilding_timeline: int  # years
    # Budget as a fraction of the LIVE cap. budget_limit alone froze
    # at generation-era dollars (strategies regenerate only on a GM
    # change, and initialize ran before set_cap_system, so the limit
    # was 2026-cap money forever); readers must re-price it against
    # the current cap via _budget_limit_live().
    budget_pct: float = 0.0


@dataclass
class AIDecision:
    """Represents an AI management decision.

    visible_fields is the fog-integrity log snapshot (fog_integrity):
    only card fields the deciding club could see through its own
    scouts. Stamped in process_daily_decisions before the decision
    enters decision_history."""
    team_name: str
    decision_type: str
    target_player: Optional[Player]
    offer_details: Dict
    priority_score: float
    reasoning: str
    timestamp: date
    visible_fields: Dict = field(default_factory=dict)


def _bought_out(player, team, current_date=None):
    """True while this club may not sign a player it bought out."""
    from buyout_window import buyout_re_sign_banned
    return buyout_re_sign_banned(
        player, getattr(team, "team_name", ""), current_date)


def _need_position(player):
    """The position a club shops for. Needs say "D"; real defencemen are
    LEFT_DEFENSE or RIGHT_DEFENSE, so both count as D."""
    pos = getattr(player, "primary_position", None)
    if pos in (PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE):
        return PlayerPosition.DEFENSE
    return pos


def _losing_streak(team, league) -> int:
    """Straight losses right now, from the results on file (0 if winning)."""
    import trade_storylines as _tsl
    return max(0, -_tsl._streak(league, getattr(team, "team_name", "")))


class AITeamManager:
    """
    Advanced AI system for managing CPU teams
    Handles roster decisions, trades, free agency, contract negotiations
    """
    
    def __init__(self):
        self.team_strategies: Dict[str, TeamStrategy] = {}
        self.decision_history: List[AIDecision] = []
        self._cap_system: Optional[SalaryCapSystem] = None
        self.trade_offers: List[Dict] = []
        self.free_agency_targets: Dict[str, List[Player]] = {}

        # GM identity layer: who runs each AI club, and how safe his job is.
        # Strategies are derived from these, not rolled randomly.
        self.gm_identities: Dict[str, GMIdentity] = {}
        self.gm_security: Dict[str, GMJobSecurity] = {}
        self._sec_flags: Dict[str, Tuple[bool, bool, bool]] = {}  # team -> (hot_seat, tenured_winner, owner_warning)
        
        # Decision-making parameters
        self.decision_frequency = 7  # Check every 7 days
        # Game-date of the last decision pass; None = never (first
        # advance runs). Was date.today(): the weekly cadence then
        # depended on the wall clock, and save/load reset it, so a
        # loaded career ran an extra decision pass the continuous
        # career skipped (qa_beta8_perf). Persisted in saves.
        self.last_decision_date = None

        # Stories queued by AI signings (signing, market-setter, contract
        # fallout). The app flushes these into the news feed; the manager
        # holds no app ref.
        self._pending_news: List[str] = []
        
        # Market analysis cache
        self.player_values: Dict[str, int] = {}
        self.position_demand: Dict[PlayerPosition, float] = {}

        # Extension forward books, rebuilt per team each decision pass:
        # team_name -> ai_extension_planning.ExtensionPlan. Shared by the
        # extension queue and the UFA market so reserved core money is
        # never spent twice.
        self._ext_plans: Dict[str, Any] = {}
        # Rolling squad plans (ai_squad_planner), rebuilt each pass:
        # team_name -> SquadPlan. Fog-only inputs; see that module.
        self._squad_plans: Dict[str, Any] = {}

    def set_cap_system(self, cap_system: Optional[SalaryCapSystem],
                       league=None):
        """Attach the league's salary cap system for cap-relative demands."""
        self._cap_system = cap_system
        self._league_ref = league

    def drain_pending_news(self) -> List[str]:
        """Stories queued by AI signings. The app flushes these into the
        news feed with today's date."""
        try:
            pend = getattr(self, "_pending_news", None)
            self._pending_news = []
            return list(pend) if isinstance(pend, list) else []
        except Exception:
            return []

    def _team_gm(self, team: Team):
        """Return the team's General Manager staff member, if any."""
        try:
            for s in getattr(team, "staff", []) or []:
                if getattr(s, "role", None) == StaffRole.GENERAL_MANAGER:
                    return s
        except Exception:
            pass
        return None

    def initialize_team_strategies(self, teams: List[Team]):
        """Initialize AI strategies for all CPU teams"""
        for team in teams:
            if not is_human_managed(team):   # people plan for themselves
                self._seat_gm(team, teams)

    def _seat_gm(self, team: Team, teams: List[Team]) -> TeamStrategy:
        """A GM's identity, job security and plan for one club."""
        # Identity first: the strategy describes THIS GM, not a random one.
        identity = gm_identity_from_staff(team.team_name, self._team_gm(team))
        self.gm_identities[team.team_name] = identity
        roster_analysis = self._analyze_roster(team)
        # Dynamic expectations (Chris 2026-10-04): league-relative, age-aware.
        # Only the top ~5 true contenders get a Cup mandate.
        sec = GMJobSecurity(
            team_name=team.team_name,
            expectation=league_relative_expectation(team, teams),
        )
        self.gm_security[team.team_name] = sec
        self._sec_flags[team.team_name] = (sec.hot_seat, sec.tenured_winner,
                                           sec.owner_warning)

        strategy = self._generate_team_strategy(team, identity, sec,
                                                roster_analysis)
        self.team_strategies[team.team_name] = strategy

        _logger.debug(
            "AI strategy for %s: GM %s; board %s; priority %s; trades %s; "
            "needs %s; prefers youth %s",
            team.team_name, identity.describe(), sec.describe(),
            strategy.priority.value, strategy.trade_preference.value,
            [pos.value for pos in strategy.position_needs],
            strategy.prefer_youth)
        return strategy

    def _generate_team_strategy(self, team: Team, identity: Optional[GMIdentity] = None,
                                sec: Optional[GMJobSecurity] = None,
                                roster_analysis: Optional[Dict] = None) -> TeamStrategy:
        """Generate a strategy that reflects the club's actual GM.

        Roster composition sets the baseline; the GM's personality, job
        security, and recent success move it. A GM on the hot seat chases
        wins now instead of rebuilding; a tenured Cup winner stays patient.
        """
        if roster_analysis is None:
            roster_analysis = self._analyze_roster(team)
        if identity is None:
            identity = gm_identity_from_staff(team.team_name, self._team_gm(team))
        if sec is None:
            sec = self.gm_security.get(team.team_name) or GMJobSecurity(
                team_name=team.team_name,
                expectation=expectation_from_strength(roster_analysis["avg_overall"]))

        risk = compute_risk_appetite(identity, sec)

        # Determine management priority
        if roster_analysis['avg_age'] > 30 and roster_analysis['avg_overall'] < 71:  # RE-ANCHOR proxy -4
            priority = ManagementPriority.REBUILD
            prefer_youth = True
            prefer_experience = False
        elif roster_analysis['avg_overall'] > 76:  # RE-ANCHOR proxy -4
            priority = ManagementPriority.CONTEND
            prefer_youth = False
            prefer_experience = True
        elif roster_analysis['avg_age'] < 25:
            priority = ManagementPriority.DEVELOP
            prefer_youth = True
            prefer_experience = False
        else:
            priority = ManagementPriority.MAINTAIN
            # Personality breaks the tie: patient GMs develop, aggressive ones buy.
            prefer_youth = identity.patience >= 0.5
            prefer_experience = not prefer_youth

        # Job security overrides: a GM fighting for his job does not trade
        # veterans for picks, and a tenured winner does not panic-buy.
        # But the hot seat does not turn every GM into Chiarelli: only a GM
        # wired to bend under pressure (pressure_response >= 0.5) flips a
        # rebuild into win-now. A patient builder trusts his vision and
        # keeps building -- that's who he is.
        if (sec.hot_seat and not sec.owner_warning
                and identity.pressure_response >= 0.5
                and priority in (ManagementPriority.REBUILD,
                                 ManagementPriority.DEVELOP)):
            priority = ManagementPriority.CONTEND
            prefer_youth = False
            prefer_experience = True
        if sec.tenured_winner and priority == ManagementPriority.CONTEND:
            # stays contending, but patient about it (trade pref below)

            pass

        # Trade preference from the GM's aggression, nudged by job security.
        # The hot-seat nudge scales with how THIS gm handles pressure; a
        # a GM under owner warning gets reined in by the board instead of going brash.
        agg = identity.aggression \
            + (0.15 * identity.pressure_response if sec.hot_seat else 0.0) \
            - (0.15 if sec.tenured_winner else 0.0) \
            - (0.15 if sec.owner_warning else 0.0)
        # Bands recalibrated to generated aggression (~0.44-0.58 at
        # neutral ambition; gate 2026-12-24: 30/32 GMs MODERATE).
        if agg >= 0.60:
            trade_pref = TradePreference.AGGRESSIVE
        elif agg >= 0.50:
            trade_pref = TradePreference.MODERATE
        elif agg >= 0.40:
            trade_pref = TradePreference.CONSERVATIVE
        else:
            trade_pref = TradePreference.INACTIVE

        # Identify position needs
        position_needs = self._identify_position_needs(team)

        # Budget: aggressive / hot-seat GMs spend closer to the cap.
        # Prefer the team's own (era-correct) cap; _cap_system may not
        # be attached yet at initialize time.
        cap = int(getattr(team, "salary_cap", 0) or 0) \
            or (self._cap_system.current_cap if self._cap_system
                else DEFAULT_CAP)
        budget_pct = 0.82 + 0.16 * risk
        budget_limit = int(cap * budget_pct)

        return TeamStrategy(
            priority=priority,
            trade_preference=trade_pref,
            budget_limit=budget_limit,
            min_roster_age=18 if prefer_youth else 23,
            max_roster_age=30 if prefer_youth else 37,
            position_needs=position_needs,
            salary_cap_tolerance=0.80 + 0.15 * risk,
            prefer_youth=prefer_youth,
            prefer_experience=prefer_experience,
            risk_tolerance=risk,
            # A GM under owner warning doesn't get to mortgage anything: the board
            # vetoes pick and prospect deals on his way out.
            will_trade_picks=(priority != ManagementPriority.REBUILD
                              and not sec.owner_warning),
            # Prospects move for a contender, or for a hot-seat GM who is
            # wired to panic -- never while the owner's warning has him leashed.
            will_trade_prospects=(
                not sec.owner_warning and (
                    priority == ManagementPriority.CONTEND
                    or (sec.hot_seat and identity.pressure_response >= 0.5))),
            rebuilding_timeline=(max(2, min(5, int(round(5 - 3 * identity.patience))))
                               if priority == ManagementPriority.REBUILD else 0),
            budget_pct=budget_pct,
        )

    def _budget_limit_live(self, team, strategy) -> int:
        """Strategy budget re-priced against the live cap era."""
        try:
            pct = float(getattr(strategy, "budget_pct", 0) or 0)
            cap = int(getattr(team, "salary_cap", 0) or 0)
            if pct > 0 and cap > 0:
                return int(cap * pct)
        except Exception:
            pass
        return int(getattr(strategy, "budget_limit", 0) or 0)

    def _spendable(self, team, strategy=None) -> int:
        """Dollars this club may still add: the tighter of the day-gate
        headroom (buried/dead/bonus already spent) and the GM's budget
        room on the same gate-charge basis. Roster-salary arithmetic
        overshot by the full buried+dead stack ($10-26M by 2033)."""
        from salary_cap_system import cap_headroom, gate_charge
        # Hard ceiling + LTIR relief, never the summer +10% (2026-12-29
        # cap audit): AI clubs spent September to the summer ceiling,
        # then sat raw-over-cap all season shedding via wire discount
        # instead of real money. The summer overage stays available
        # to the human GM, who must shed by opening night; AI
        # additions price against the ceiling that binds in October.
        room = int(cap_headroom(team))
        if strategy is not None:
            room = min(room, self._budget_limit_live(team, strategy)
                       - int(gate_charge(team)))
        # Board player budget (Item 4): a cash-poor club's board
        # envelope binds harder than cap or strategy. Room may go
        # negative (committed over budget) -- then no additions until
        # cash is shed; floor compliance has its own league path.
        try:
            import club_finances as _cf_ai
            _board_room = _cf_ai.board_room(team)
            if _board_room is not None:
                room = min(room, int(_board_room))
        except Exception:
            pass
        return room
    
    def _analyze_roster(self, team: Team) -> Dict:
        """Analyze team roster composition"""
        if not hasattr(team, 'roster') or not team.roster:
            return {
                'avg_age': 25,
                'avg_overall': 70,
                'total_salary': 50_000_000,
                'position_balance': 0.5
            }
        
        total_age = sum(player.age for player in team.roster)
        # Tier-based (Muck 2026-10-01): team strength from tier
        # representatives -- the same gauge the human reads.
        try:
            from attribute_composites import tier_proxy_overall as _tpo2
            total_overall = sum(_tpo2(player.overall_rating())
                               for player in team.roster)
        except Exception:
            total_overall = sum(player.overall_rating()
                               for player in team.roster)
        total_salary = sum(getattr(player, 'salary', 750000) for player in team.roster)
        
        return {
            'avg_age': total_age / len(team.roster),
            'avg_overall': total_overall / len(team.roster),
            'total_salary': total_salary,
            'roster_size': len(team.roster),
            'position_balance': self._calculate_position_balance(team.roster)
        }
    
    def _calculate_position_balance(self, roster: List[Player]) -> float:
        """Calculate how balanced the roster positions are"""
        position_counts = {}
        for player in roster:
            pos = player.primary_position
            position_counts[pos] = position_counts.get(pos, 0) + 1
        
        # Ideal distribution: ~12F, 6D, 2G out of 20 players
        ideal_ratios = {
            PlayerPosition.CENTER: 4,
            PlayerPosition.LEFT_WING: 4, 
            PlayerPosition.RIGHT_WING: 4,
            PlayerPosition.DEFENSE: 6,
            PlayerPosition.GOALIE: 2
        }
        
        balance_score = 0
        for pos, ideal_count in ideal_ratios.items():
            actual_count = sum(1 for p in roster if _need_position(p) == pos)
            ratio = min(actual_count / ideal_count, ideal_count / max(actual_count, 1))
            balance_score += ratio
        
        return balance_score / len(ideal_ratios)
    
    def _identify_position_needs(self, team: Team) -> List[PlayerPosition]:
        """Identify which positions the team needs to address"""
        if not hasattr(team, 'roster') or not team.roster:
            return []
        
        position_counts = {}
        position_quality = {}
        
        for player in team.roster:
            pos = _need_position(player)
            position_counts[pos] = position_counts.get(pos, 0) + 1
            
            if pos not in position_quality:
                position_quality[pos] = []
            # Tier representatives (Muck 2026-10-01), not 1-point overalls.
            try:
                from attribute_composites import tier_proxy_overall as _tpo3
                position_quality[pos].append(
                    _tpo3(player.overall_rating()))
            except Exception:
                position_quality[pos].append(player.overall_rating())
        
        needs = []
        
        # Check for quantity needs
        if position_counts.get(PlayerPosition.CENTER, 0) < 3:
            needs.append(PlayerPosition.CENTER)
        if position_counts.get(PlayerPosition.LEFT_WING, 0) < 3:
            needs.append(PlayerPosition.LEFT_WING)
        if position_counts.get(PlayerPosition.RIGHT_WING, 0) < 3:
            needs.append(PlayerPosition.RIGHT_WING)
        if position_counts.get(PlayerPosition.DEFENSE, 0) < 5:
            needs.append(PlayerPosition.DEFENSE)
        if position_counts.get(PlayerPosition.GOALIE, 0) < 2:
            needs.append(PlayerPosition.GOALIE)
        
        # Check for quality needs (average rating below 70)
        for pos, ratings in position_quality.items():
            if ratings and sum(ratings) / len(ratings) < 70:
                if pos not in needs:
                    needs.append(pos)
        
        return needs
    
    def daily_compliance(self, teams, free_agents, current_date):
        """Daily hard-bounds pass for every AI-run club (incl. the
        bulk/auto user club): 23-man max, dressable minimum, cap
        ceiling, salary floor. Cheap checks first; only clubs out of
        bounds pay for fixes. Re-soak: over-cap 10 team-seasons (worst
        -$11.3M), rosters 19-31 -- weekly decisions alone never bound
        either. Never raises; returns {team_name: actions}."""
        out = {}
        self._current_date = current_date
        try:
            import roster_limits as _rl
            from salary_cap_system import cap_breakdown
        except Exception:
            return out
        for team in teams or []:
            try:
                if is_human_managed(team):
                    continue
                actions = []
                # Host ruling exemption: a human ruled this club may
                # sit over (host_rulings.py); AI compliance must not
                # silently undo the ruling. Require_fix/no ruling =
                # normal compliance.
                try:
                    import host_rulings as _hr_ai
                    _lg_ai = getattr(self, "_league_ref", None)
                    if (_hr_ai.ruling_active(_lg_ai, team.team_name,
                                             "roster", current_date)
                            and _hr_ai.ruling_active(
                                _lg_ai, team.team_name, "cap",
                                current_date)):
                        continue
                except Exception:
                    pass
                # 23-man / dressable minimum / fillers.
                try:
                    done = _rl.ai_roster_compliance(
                        team, getattr(self, "_league_ref", None))
                    if any(done.values()):
                        actions.append(f"roster {done}")
                except Exception:
                    pass
                if len(getattr(team, "roster", []) or []) > 23:
                    n = self._trim_roster_to_best_23(team, current_date)
                    if n:
                        actions.append(f"trim {n}")
                # Merit promotion (pool lane): best available farm
                # player surfaces daily, worst NHLer demoted/waived.
                # Without this, recalls fired only on dress shortfalls
                # and AHL p90 talent sat below a diluted NHL lineup.
                try:
                    _swaps = _rl.promote_best_available(
                        team, getattr(self, "_league_ref", None))
                    if _swaps:
                        actions.append(
                            "merit " + ",".join(
                                f"{getattr(u, 'full_name', '?')}up/"
                                f"{getattr(d, 'full_name', '-') if d else '-'}down"
                                for u, d in _swaps))
                except Exception:
                    pass
                # Cap ceiling enforcement, as a reusable pass: it runs
                # here and again after floor/depth/re-ensure, because
                # those steps can re-add charge. Target is the DAY
                # GATE (gate_charge <= cap + LTIR relief), not raw
                # over_cap: the old raw-total target shed salary and
                # stacked buyout dead cap on clubs that were already
                # LTIR/filler compliant. Every iteration must reduce
                # the overage or the pass stops (no spin, no residue
                # break while a legal shed remains).
                def _enforce_cap():
                    from salary_cap_system import (
                        gate_charge as _gc, effective_ceiling as _ec,
                        player_aav as _aav,
                        minor_league_cap_charge as _buried_chg)
                    def _ovr(p):
                        try:
                            return float(p.overall_rating())
                        except Exception:
                            return 0.0
                    def _buyout_blocked(p):
                        # execute_buyout refuses NMC *and* NTC without
                        # consent. Beta8 soak: buyout candidates were
                        # filtered on NMC only, the single picked
                        # candidate was NTC, _buyout returned 0, and
                        # the pass declared "no legal shed" residue
                        # with movable money still on the roster --
                        # AI cap_over errors persisted for days.
                        # The league's buyout window binds every club;
                        # outside it money moves by waivers and demotion.
                        from transaction_windows import buyout_window
                        if not buyout_window(current_date):
                            return True
                        c = getattr(p, "contract", None)
                        return bool(
                            getattr(c, "no_movement_clause", False)
                            or getattr(c, "no_trade_clause", False)
                            or getattr(p, "no_movement_clause", False)
                            or getattr(p, "no_trade_clause", False))
                    def _buyout(p, charge_now):
                        """Buy out p if it actually saves gate money
                        this season; returns savings or 0."""
                        try:
                            from buyout_math import buyout_schedule
                            _tot, _annual, _yrs, _rows = buyout_schedule(
                                    p, current_date)
                            if not _rows:
                                return 0
                            savings = charge_now - int(_annual)
                            if savings <= 0:
                                return 0
                            import buyout_window as _bw
                            league = getattr(self, "_league_ref", None)
                            from buyout_math import first_season
                            _sy = first_season(
                                getattr(league, "season_year", 0)
                                or getattr(team, "_cap_season_year", 0)
                                or 2026, current_date)
                            _bt, _ba, _by, _brows = _bw.execute_buyout(
                                league, team, p, season_year=_sy,
                                today=current_date)
                            if not _brows:
                                return 0  # refused (NMC/non-owner)
                            for _lst in (getattr(team, "roster", None),
                                         getattr(team, "ahl_roster", None)):
                                if _lst is not None and p in _lst:
                                    _lst.remove(p)
                            if league is not None and p not in (
                                    getattr(league, "free_agents", [])
                                    or []):
                                league.free_agents.append(p)
                            actions.append(
                                f"cap-buyout "
                                f"{getattr(p, 'full_name', '?')}")
                            return savings
                        except Exception:
                            return 0
                    for _guard in range(60):
                        # Hard ceiling + LTIR year-round for AI clubs
                        # (2026-12-29 cap audit): enforcing only the
                        # summer +10% ceiling let AI payrolls sit
                        # $5-10M raw-over from September on, shed on
                        # paper via wire discount instead of real
                        # money. The human GM keeps the summer rule
                        # (day gate); AI compliance targets October.
                        over = _gc(team) - _ec(team)
                        if over <= 0:
                            return
                        # 1. Dress-safe demotions, worst-first among
                        # those whose relief covers the overage, else
                        # the largest relief available (demoting a
                        # cheap two-way for $825k while $10M over just
                        # burned the old 12-iteration guard).
                        cands = []
                        for p in (getattr(team, "roster", None) or []):
                            c = getattr(p, "contract", None)
                            if c is None or bool(getattr(
                                    p, "emergency_filler", False)):
                                continue
                            if bool(getattr(c, "no_movement_clause",
                                            False)) or bool(getattr(
                                    p, "no_movement_clause", False)):
                                continue
                            if bool(getattr(p, "on_waivers", False)):
                                continue  # gate already counts buried
                            if str(getattr(p, "ir_status", "None")
                                   or "None") in ("IR", "LTIR"):
                                continue  # demotion kills LTIR relief
                            relief = _aav(p) - _buried_chg(p)
                            if relief <= 0:
                                continue
                            if _rl.would_break_dress_minimum(team, [p]):
                                continue
                            cands.append((p, relief))
                        if cands:
                            covering = [(p, r) for p, r in cands
                                        if r >= over]
                            if covering:
                                ordered = sorted(
                                    covering,
                                    key=lambda pr: _ovr(pr[0]))
                            else:
                                # Largest relief; worst player breaks ties.
                                ordered = sorted(
                                    cands,
                                    key=lambda pr: (-pr[1],
                                                    _ovr(pr[0])))
                            _demoted = False
                            for pick, _r in ordered:
                                try:
                                    import waiver_system as _ws
                                    if not _ws.demote_or_waive(
                                            team, pick,
                                            league=getattr(
                                                self, "_league_ref", None)):
                                        continue
                                    actions.append(
                                        f"cap-demote "
                                        f"{getattr(pick, 'full_name', '?')}")
                                    _demoted = True
                                    break
                                except Exception:
                                    continue
                            if _demoted:
                                continue
                        # 2. Buy out buried one-way money (dead cap is
                        # cheaper than the buried charge). Worst-first
                        # among savings that cover the overage, else
                        # largest savings. No $2M salary floor: a $1.6M
                        # buried deal still sheds real money.
                        buried = []
                        for p in (getattr(team, "ahl_roster", None)
                                  or []):
                            if _buyout_blocked(p):
                                continue
                            chg = _buried_chg(p)
                            if chg <= 0:
                                continue
                            try:
                                from buyout_math import buyout_schedule
                                _t, _ann, _y, _rows = buyout_schedule(
                                    p, current_date)
                                sav = chg - int(_ann) if _rows else 0
                            except Exception:
                                sav = 0
                            if sav > 0:
                                buried.append((p, chg, sav))
                        if buried:
                            covering = [b for b in buried if b[2] >= over]
                            if covering:
                                ordered = sorted(
                                    covering,
                                    key=lambda b: _ovr(b[0]))
                            else:
                                ordered = sorted(
                                    buried,
                                    key=lambda b: (-b[2], _ovr(b[0])))
                            _done = False
                            for pick, chg, _s in ordered:
                                if _buyout(pick, chg) > 0:
                                    _done = True
                                    break
                            if _done:
                                continue
                        # 3. Still over at the dress minimum with no
                        # buried money: buy out the worst roster deal
                        # (fillers cover the dress hole cap-exempt).
                        # The old pass broke here as "dead cap only"
                        # even when the roster itself was the excess.
                        roster_cands = []
                        for p in (getattr(team, "roster", None) or []):
                            c = getattr(p, "contract", None)
                            if c is None or bool(getattr(
                                    p, "emergency_filler", False)):
                                continue
                            if _buyout_blocked(p):
                                continue
                            if str(getattr(p, "ir_status", "None")
                                   or "None") in ("IR", "LTIR"):
                                continue
                            chg = _aav(p)
                            if chg <= 0:
                                continue
                            try:
                                from buyout_math import buyout_schedule
                                _t, _ann, _y, _rows = buyout_schedule(
                                    p, current_date)
                                sav = chg - int(_ann) if _rows else 0
                            except Exception:
                                sav = 0
                            if sav > 0:
                                roster_cands.append((p, chg, sav))
                        if roster_cands:
                            covering = [b for b in roster_cands
                                        if b[2] >= over]
                            if covering:
                                ordered = sorted(
                                    covering,
                                    key=lambda b: _ovr(b[0]))
                            else:
                                ordered = sorted(
                                    roster_cands,
                                    key=lambda b: (-b[2], _ovr(b[0])))
                            _done = False
                            for pick, chg, _s in ordered:
                                if _buyout(pick, chg) > 0:
                                    _done = True
                                    break
                            if _done:
                                continue
                        # 4. Demote + backfill at the dress minimum
                        # (beta8 soak cap_over class): every skater
                        # is dressed (18+2 exactly), so step 1 finds
                        # nobody, and buyouts are clause-blocked or
                        # savings-negative -- yet demoting a one-way
                        # deal still sheds the burial exemption and
                        # ensure_legal_lineup backfills cap-checked
                        # (recall only if it fits the freed room,
                        # else a cap-exempt league filler). Worst
                        # movable contract first among those covering
                        # the overage. The iteration only counts if
                        # the overage actually fell; otherwise the
                        # residue below is honest.
                        _bf = []
                        for p in (getattr(team, "roster", None)
                                  or []):
                            c = getattr(p, "contract", None)
                            if c is None or bool(getattr(
                                    p, "emergency_filler", False)):
                                continue
                            if bool(getattr(c, "no_movement_clause",
                                            False)) or bool(getattr(
                                    p, "no_movement_clause", False)):
                                continue
                            if bool(getattr(p, "on_waivers", False)):
                                continue
                            if str(getattr(p, "ir_status", "None")
                                   or "None") in ("IR", "LTIR"):
                                continue
                            relief = _aav(p) - _buried_chg(p)
                            if relief > 0:
                                _bf.append((p, relief))
                        if _bf:
                            covering = [(p, r) for p, r in _bf
                                        if r >= over]
                            if covering:
                                ordered = sorted(
                                    covering,
                                    key=lambda pr: _ovr(pr[0]))
                            else:
                                ordered = sorted(
                                    _bf,
                                    key=lambda pr: (-pr[1],
                                                    _ovr(pr[0])))
                            _progressed = False
                            for pick, _r in ordered:
                                try:
                                    import waiver_system as _ws
                                    if not _ws.demote_or_waive(
                                            team, pick,
                                            league=getattr(
                                                self, "_league_ref", None)):
                                        continue
                                except Exception:
                                    continue
                                try:
                                    _rl.ensure_legal_lineup(
                                        team,
                                        league=getattr(
                                            self, "_league_ref", None))
                                    _rl.scrub_team_lineup(team)
                                except Exception:
                                    pass
                                if _gc(team) - _ec(team) < over:
                                    actions.append(
                                        f"cap-demote-backfill "
                                        f"{getattr(pick, 'full_name', '?')}")
                                    _progressed = True
                                break
                            if _progressed:
                                continue
                        actions.append(
                            f"over-cap residue ${over/1e6:.1f}M "
                            f"(no legal shed: NMC/LTIR/dead cap)")
                        return
                _enforce_cap()
                # Salary floor: sign back up the same day -- except
                # PD-21 market-first window (Jul 1-14): no force-sign
                # while the human Jul 1 market is live; Jul 15 hard
                # heal resumes (exploit_rulings_pd21, reversible).
                try:
                    import exploit_rulings_pd21 as _pd21_floor
                    _floor_deferred = _pd21_floor.floor_market_window(
                        current_date)
                except Exception:
                    _floor_deferred = False
                try:
                    bd = cap_breakdown(team)
                    if bd.get("under_floor") and _floor_deferred:
                        actions.append("floor-deferred-market-window")
                    elif bd.get("under_floor"):
                        made = self._enforce_salary_floor(
                            team, free_agents, current_date)
                        if made:
                            actions.append(f"floor-sign {made}")
                except Exception:
                    pass
                # Skeleton roster: depth signings to 22.
                try:
                    if _active_count(team) < 20:
                        made = self._ensure_roster_depth(
                            team, free_agents, current_date)
                        if made:
                            actions.append(f"depth-sign {made}")
                except Exception:
                    pass
                # Cap/floor/depth moves above can themselves break
                # dress/SPC/lineup bounds; re-ensure before returning
                # so the day ends compliant, not just started that way.
                try:
                    if (not _rl.can_dress_lineup(team)
                            or _rl.active_roster_count(team) > 23
                            or _rl.spc_count(team) > _rl.SPC_LIMIT):
                        done2 = _rl.ai_roster_compliance(
                            team, getattr(self, "_league_ref", None))
                        if any(done2.values()):
                            actions.append(f"re-ensure {done2}")
                    _came = _rl.cover_positions(
                        team, getattr(self, "_league_ref", None))
                    if _came:
                        actions.append("position-recall "
                                       + ", ".join(_came))
                    _rl.scrub_team_lineup(team)
                except Exception:
                    pass
                # Final cap enforcement: floor/depth/re-ensure above
                # can re-add charge after the first pass. Then dress
                # cover with cap-exempt fillers only if the shed
                # opened a hole (recalls are cap-checked inside
                # ensure_legal_lineup, fillers are exempt).
                try:
                    _enforce_cap()
                    if not _rl.can_dress_lineup(team):
                        _rl.ensure_legal_lineup(
                            team, league=getattr(self, "_league_ref", None))
                        _rl.scrub_team_lineup(team)
                except Exception:
                    pass
                if actions:
                    out[team.team_name] = actions
            except Exception:
                continue
        # AHL hard-cap timing: enforce AFTER today's demotions, not
        # only start-of-day (maintenance) -- otherwise cap/trim
        # demotions leave farms >34 at the nightly invariant check.
        try:
            _lg = getattr(self, "_league_ref", None)
            if _lg is not None:
                import ahl_system as _ahl_bounds
                _ahl_bounds.enforce_long_run_bounds(_lg)
        except Exception:
            pass
        return out

    def rollover_roster_fill(self, teams, free_agents, current_date,
                             league=None, app=None):
        """Jul 1 rollover: rebuild lines + fill AI rosters to legal.

        Year playtest (2027-07-01 census): 156 lineup slots held players
        no longer on the NHL roster, 109 unavailable (107 unsigned),
        19 AI clubs dress-short uncoverable, 14 under the salary floor.
        Root: _start_offseason jumps straight to Jul 1 and returns, so
        that day's daily_compliance never runs; the RFA pass's own
        compliance sweep only covers the dress minimum (no floor), and
        scrub kept unsigned players dressed. The user landed on Jul 1
        facing a league of stale lines and skeleton rosters that only
        healed on the Jul 2 tick.

        This pass runs inside _start_offseason, after the RFA/UFA
        release machinery, before the Jul 1 welcome:
          1. Backstop July releases (fillers + unsigned UFAs) in case
             the RFA pass died before its own sweep -- idempotent.
          2. AI clubs: ai_roster_compliance with
             allow_fa_signings=False (recalls -> waiver claims ->
             loans -> fillers, guaranteed dressable 18+2), then line
             rebuild. NO market signings of any kind here -- not
             emergency, not salary-floor, not depth: the previous
             version signed the best FA for every short club and
             floor-signed every under-floor club inside
             _start_offseason, so the human GM opened Jul 1 to a
             drained market (149 pre-existing FAs gone, best
             remaining 81). Under-floor clubs are recorded in
             summary["floor_deferred"] and heal at the Jul 15 hard
             floor heal (PD-21 market-first Jul 1-14), with
             the human in the market.
          3. Human clubs: lines rebuild only (scrub invalid slots,
             populate an empty lineup). Recalls, signings and the
             floor stay the human GM's decisions. A bulk/auto-run
             user club is AI-run (is_human_managed False) and gets
             the same no-market-signing AI fill.
        Never raises; returns a summary dict for news/tests."""
        summary = {"teams": 0, "ai_filled": 0, "human_scrubbed": 0,
                   "signings": 0, "floor_signings": 0, "recalls": 0,
                   "lineup_fixed": 0, "still_short": [],
                   "still_under_floor": [], "floor_deferred": []}
        try:
            import roster_limits as _rl
            from salary_cap_system import cap_breakdown
        except Exception:
            return summary
        if league is not None:
            try:
                self._league_ref = league
            except Exception:
                pass
        self._current_date = current_date
        clubs = [t for t in (teams or [])
                 if getattr(t, "league_name", "National Hockey League")
                 == "National Hockey League"]
        if not clubs:
            clubs = list(teams or [])
        # 1. July release backstops (no-ops when the RFA pass ran).
        try:
            for team in clubs:
                try:
                    _rl.release_all_fillers(team)
                except Exception:
                    continue
            if league is not None:
                _rl.july_release_unsigned_ufas(league, app)
        except Exception:
            pass
        for team in clubs:
            summary["teams"] += 1
            try:
                if is_human_managed(team):
                    _rl.ensure_team_lines_populated(team)
                    _lu, _fx = _rl.scrub_team_lineup(team)
                    summary["lineup_fixed"] += int(_fx or 0)
                    summary["human_scrubbed"] += 1
                    continue
                # Host ruling exemption, same as daily_compliance.
                try:
                    import host_rulings as _hr_roll
                    _lg_roll = getattr(self, "_league_ref", None)
                    if (_hr_roll.ruling_active(_lg_roll, team.team_name,
                                               "roster", current_date)
                            and _hr_roll.ruling_active(
                                _lg_roll, team.team_name, "cap",
                                current_date)):
                        _rl.ensure_team_lines_populated(team)
                        continue
                except Exception:
                    pass
                done = _rl.ai_roster_compliance(
                    team, getattr(self, "_league_ref", None),
                    allow_fa_signings=False)
                summary["signings"] += int(done.get("signings") or 0)
                summary["recalls"] += int(done.get("recalled") or 0) \
                    + int(done.get("emergency_recalled") or 0)
                summary["lineup_fixed"] += int(
                    done.get("lineup_fixed") or 0)
                # Salary floor: DEFERRED (PD-21 market-first).
                # Floor signings inside _start_offseason preempted
                # the human GM's Jul 1 market; daily_compliance
                # force-signs only from the Jul 15 hard heal.
                # Record the deferral, sign nobody.
                try:
                    if cap_breakdown(team).get("under_floor"):
                        summary["floor_deferred"].append(team.team_name)
                except Exception:
                    pass
                # Re-ensure dressability (still no market signings),
                # then rebuild lines from the final roster.
                try:
                    if not _rl.can_dress_lineup(team):
                        done2 = _rl.ai_roster_compliance(
                            team, getattr(self, "_league_ref", None),
                            allow_fa_signings=False)
                        summary["signings"] += int(
                            done2.get("signings") or 0)
                        summary["recalls"] += int(
                            done2.get("recalled") or 0)
                except Exception:
                    pass
                _rl.ensure_team_lines_populated(team)
                _lu, _fx = _rl.scrub_team_lineup(team)
                summary["lineup_fixed"] += int(_fx or 0)
                summary["ai_filled"] += 1
                if not _rl.can_dress_lineup(team):
                    summary["still_short"].append(team.team_name)
                try:
                    if cap_breakdown(team).get("under_floor"):
                        summary["still_under_floor"].append(team.team_name)
                except Exception:
                    pass
            except Exception:
                continue
        # Final league-wide sweep: per-club processing is sequential
        # and cross-club (waiver claims / emergency loans move bodies
        # off clubs already processed), so a club made dressable
        # early can be short or stale-lined by the end. Re-verify
        # every club once, no market signings, and bound the FA pool
        # after the July releases that followed prune_long_run
        # (v92 seed30: fa_pool_over at 1,461).
        try:
            _repair = self.offseason_roster_repair(
                clubs, league, current_date)
            summary["lineup_fixed"] += int(
                _repair.get("lineup_fixed") or 0)
            summary["fa_pruned"] = int(_repair.get("fa_pruned") or 0)
            summary["still_short"] = list(
                _repair.get("still_short") or [])
        except Exception:
            pass
        return summary

    def offseason_roster_repair(self, teams, league=None,
                                current_date=None):
        """No-market-signing repair sweep for offseason end states.

        Fixes what sequential per-club passes and post-rollover
        pipeline moves (callups superseding fillers, merit-swap
        demotions stranding lineup slots) leave behind, without
        touching the FA market the human GM is bidding in:
        AI clubs release unneeded fillers, re-ensure dressable
        18+2 from within (recalls/waivers/loans/fillers), and
        scrub lines; human clubs get the line scrub only. The FA
        pool is pruned to its bound (lowest keep-value dropped,
        best of the market untouched). Salary floor is NOT
        repaired here -- Jul 1 floor signings preempt the human
        market by design and heal on the Jul 2 daily tick.
        Never raises; returns a summary dict."""
        summary = {"teams": 0, "released_fillers": 0,
                   "lineup_fixed": 0, "fa_pruned": 0,
                   "still_short": []}
        try:
            import roster_limits as _rl
        except Exception:
            return summary
        if league is not None:
            try:
                self._league_ref = league
            except Exception:
                pass
        if current_date is not None:
            self._current_date = current_date
        clubs = [t for t in (teams or [])
                 if getattr(t, "league_name", "National Hockey League")
                 == "National Hockey League"]
        if not clubs:
            clubs = list(teams or [])
        for team in clubs:
            summary["teams"] += 1
            try:
                if is_human_managed(team):
                    _rl.ensure_team_lines_populated(team)
                    _lu, _fx = _rl.scrub_team_lineup(team)
                    summary["lineup_fixed"] += int(_fx or 0)
                    continue
                summary["released_fillers"] += int(
                    _rl.release_unneeded_fillers(
                        team, league=league) or 0)
                if not _rl.can_dress_lineup(team):
                    _rl.ai_roster_compliance(
                        team, league, allow_fa_signings=False)
                _rl.ensure_team_lines_populated(team)
                _lu, _fx = _rl.scrub_team_lineup(team)
                summary["lineup_fixed"] += int(_fx or 0)
                if not _rl.can_dress_lineup(team):
                    summary["still_short"].append(team.team_name)
            except Exception:
                continue
        if league is not None:
            try:
                import ahl_league as _ahl
                summary["fa_pruned"] = int(
                    _ahl.prune_fa_pool(league) or 0)
            except Exception:
                pass
        return summary

    def process_daily_decisions(self, teams: List[Team], free_agents: List[Player],
                               current_date: date) -> List[AIDecision]:
        """Process daily AI management decisions for all teams"""
        decisions = []
        self._current_date = current_date
        
        # Only make decisions every few days
        if self.last_decision_date is not None and \
                (current_date - self.last_decision_date).days < self.decision_frequency:
            return decisions
        
        # R1 (roster limits) compliance runs in daily_compliance()
        # for every AI club every day (this weekly pass previously
        # called ai_roster_compliance(team, ...) with `team` undefined
        # before the loop -- NameError swallowed, compliance never ran;
        # re-soak rosters sat at 19-31).

        for team in teams:
            if is_human_managed(team):
                continue

            strategy = self._strategy_for(team)

            # Weekly board review: the GM's job security moves with results,
            # and a change in seat status rewrites his strategy.
            self._weekly_board_review(team, current_date)
            # Assistant-coach chairs: the AI keeps its bench staffed. A
            # vacancy (new-HC house cleaning, old-save backfill) is filled
            # from the carousel first, then the FA pool by fit. Cheap
            # no-op when the bench is full. Never raises.
            try:
                _dr = importlib.import_module("dressing_room")
                _dr.ai_hire_assistant_coach(
                    team, league=getattr(self, "_league_ref", None),
                    date_str=str(current_date)[:10])
            except Exception:
                pass
            strategy = self.team_strategies.get(team.team_name, strategy)
            identity = self.gm_identities.get(team.team_name)
            sec = self.gm_security.get(team.team_name)

            # Extension forward book: which pieces are due, what their
            # raises cost, what's safe to spend on everything else. Built
            # fresh each pass; the extension queue and the UFA market both
            # read it so reserved core money is never spent twice.
            try:
                self._ext_plans[team.team_name] = self._build_extension_plan(
                    team, identity, strategy, current_date)
            except Exception:
                pass

            # Rolling squad planner (prompt pack 5): 4-year cliff map,
            # cap horizon, pipeline/hoarding discipline, prospect ETA
            # vs minutes. Refreshes position needs every pass (they
            # previously froze at strategy generation / GM change) and
            # is read by FA priority/term, extensions, prospect
            # signings/releases, promotions and sell ordering below.
            try:
                import ai_squad_planner as _asp
                if _asp.planner_enabled():
                    _lg = getattr(self, "_league_ref", None)
                    _sy = int(getattr(_lg, "season_year", 0)
                              or current_date.year)
                    _cap = int(getattr(
                        getattr(self, "_cap_system", None),
                        "current_cap", 0) or 0)
                    _plan = _asp.build_plan(team, season_year=_sy,
                                            cap_ceiling=_cap,
                                            strategy=strategy)
                    self._squad_plans[team.team_name] = _plan
                    _needs = list(self._identify_position_needs(team))
                    _pos_map = {"C": PlayerPosition.CENTER,
                                "LW": PlayerPosition.LEFT_WING,
                                "RW": PlayerPosition.RIGHT_WING,
                                "D": PlayerPosition.DEFENSE,
                                "G": PlayerPosition.GOALIE}
                    for _code, _pos in _pos_map.items():
                        if (_plan.need(_code, 0) >= 0.45
                                or _plan.need(_code, 1) >= 0.60) \
                                and _pos not in _needs:
                            _needs.append(_pos)
                    strategy.position_needs = _needs
            except Exception:
                pass

            # Check for various decision types
            team_decisions = []

            # 1. Free agency decisions
            fa_decisions = self._evaluate_free_agency(team, strategy, free_agents, current_date)
            team_decisions.extend(fa_decisions)

            # 2. Trade decisions (identity threads through: _sell_pressure
            # reads GM personality + skill for the panic/discount gauge)
            trade_decisions = self._evaluate_trades(team, strategy, teams,
                                                    current_date,
                                                    identity=identity)
            team_decisions.extend(trade_decisions)

            # 3. Roster management
            roster_decisions = self._evaluate_roster_moves(team, strategy, current_date)
            team_decisions.extend(roster_decisions)

            # 4. Contract extensions
            contract_decisions = self._evaluate_contract_extensions(team, strategy, current_date)
            team_decisions.extend(contract_decisions)

            # 5. Prospect signings: lock up drafted rookies to ELCs when they
            # deserve it (top talent / NHL-ready) or need it (rights expiring,
            # roster hole). A user signs his picks; the AI does too.
            if identity is not None and sec is not None:
                sign_decisions = self._evaluate_prospect_signings(
                    team, strategy, identity, sec, current_date)
                team_decisions.extend(sign_decisions)

            # Execute the decisions this manager owns end-to-end (FA
            # signings, extensions, prospect signings, gated promotions).
            # Trade offers remain proposals (they go through negotiation).
            self._execute_decisions(team, team_decisions)

            # D46 (Wave B): the salary floor is a hard league rule. An AI
            # club that slipped under it (salary dump, UFAs walking) signs
            # its way back up the same day -- never left illegal overnight.
            # PD-21 exception: Jul 1-14 market-first window defers the
            # force-sign to the Jul 15 hard heal.
            try:
                import exploit_rulings_pd21 as _pd21_floor2
                if not _pd21_floor2.floor_market_window(current_date):
                    self._enforce_salary_floor(
                        team, free_agents, current_date)
            except Exception:
                pass

            # BPA ROSTER MANAGEMENT: A GM keeps his 23 BEST players and
            # constantly upgrades. Trim the fat (over 23 = waive worst),
            # then check if any FA is clearly better than the worst at
            # his position. The roster should always be the best it can be.
            try:
                self._trim_roster_to_best_23(team, current_date)
            except Exception:
                pass
            try:
                self._upgrade_roster_bpa(team, free_agents, current_date)
            except Exception:
                pass

            # ROSTER DEPTH INTELLIGENCE: A GM fills out his roster to have
            # options -- injuries, slumps, matchups. Running with a skeleton
            # crew is not a strategy. If the roster is short (under 21),
            # sign depth players from the FA pool.
            try:
                self._ensure_roster_depth(team, free_agents, current_date)
            except Exception:
                pass

            # FARM DEPTH (PD-08 lane6): a drained farm refills to a
            # dressable slate on two-way depth deals; generation
            # alone cannot hold the slate against expiries/call-ups.
            try:
                self._ensure_farm_depth(team, free_agents, current_date)
            except Exception:
                pass

            decisions.extend(team_decisions)

        self.last_decision_date = current_date
        # Fog integrity: log only human-visible card fields per
        # decision (fog_integrity.stamp_decision), through the
        # deciding club's own scout eye.
        try:
            from fog_integrity import stamp_decision as _stamp_fog
            _by_name = {getattr(t, "team_name", ""): t for t in teams}
            for _d in decisions:
                _stamp_fog(_d, _by_name.get(
                    getattr(_d, "team_name", "")))
        except Exception:
            pass
        self.decision_history.extend(decisions)
        # Bound retained history (memory growth): only recent
        # decisions are ever read back.
        if len(self.decision_history) > 2000:
            del self.decision_history[:-2000]

        return decisions

    def _weekly_board_review(self, team: Team, current_date: date):
        """Update the AI GM's job security from results; refresh his
        strategy if his seat status changed (hot seat <-> stable)."""
        sec = self.gm_security.get(team.team_name)
        identity = self.gm_identities.get(team.team_name)
        if sec is None or identity is None:
            return
        league = getattr(self, "_league_ref", None)
        champ = getattr(league, "_last_cup_champ", None) if league else None
        season_year = getattr(league, "season_year", current_date.year) if league else current_date.year
        try:
            season_year = int(season_year)
        except (TypeError, ValueError):
            season_year = current_date.year
        update_job_security(sec, identity, team, champ, season_year)

        if sec.gm_fired:
            # The owner carried out the threat: the old GM is gone and a
            # REAL replacement is hired from the free-agent GM pool (D20) --
            # no more placeholder identity with the old Staff silently
            # staying on the roster. New GM, new ledger (D48): the
            # predecessor's respect/heat does not transfer.
            _outgoing = getattr(team, "gm_name", "") or ""
            # League news: the firing is visible too, not just the hire.
            try:
                _pend = getattr(self, "_pending_news", None)
                if not isinstance(_pend, list):
                    _pend = self._pending_news = []
                if _outgoing and _outgoing != "General Manager":
                    _pend.append(
                        f"The {team.team_name} have fired general manager "
                        f"{_outgoing}.")
            except Exception:
                pass
            new_gm = self._hire_replacement_gm(team)
            identity = gm_identity_from_staff(team.team_name, new_gm)
            self.gm_identities[team.team_name] = identity
            try:
                import reputation_system as _rs
                _rs.reset_gm_ledger_on_hire(
                    getattr(self, "_league_ref", None), team.team_name)
            except Exception:
                pass
            # CLEAN HOUSE (Chris 2026-10-04): if the team was historically
            # bad -- win% under .300, the Pittsburgh 0-84 scenario -- the
            # owner doesn't just fire the GM. The coach goes too. No fans
            # and no owner would put up with that; a regime change is needed
            # to change things up.
            try:
                _w = int(getattr(team, "wins", 0) or 0)
                _l = int(getattr(team, "losses", 0) or 0)
                _otl = int(getattr(team, "ot_losses", 0) or 0)
                _gp = _w + _l + _otl
                _pct = (2.0 * _w + _otl) / (2.0 * _gp) if _gp > 0 else 0.0
                if _gp >= 20 and _pct < 0.300:
                    _fire_coach = importlib.import_module("dressing_room").fire_coach
                    _league = getattr(self, "_league_ref", None)
                    _coach_result = _fire_coach(
                        team, reason="fired",
                        date_str=str(current_date.date()) if hasattr(current_date, "date") else "",
                        league=_league)
                    if _coach_result:
                        try:
                            _pend.append(
                                f"The {team.team_name} have also fired head coach "
                                f"{_coach_result.get('name', '')} as part of a "
                                f"full regime change.")
                        except Exception:
                            pass
            except Exception:
                pass
            sec.gm_fired = False
            sec.owner_warning = False
            sec.confidence = 55.0
            sec.hot_seat = False
            sec.tenured_winner = False
            self.team_strategies[team.team_name] = self._generate_team_strategy(
                team, identity, sec)
            self._sec_flags[team.team_name] = (sec.hot_seat,
                                               sec.tenured_winner,
                                               sec.owner_warning)
            return

        flags = (sec.hot_seat, sec.tenured_winner, sec.owner_warning)
        if self._sec_flags.get(team.team_name) != flags:
            self._sec_flags[team.team_name] = flags
            # The man managing the club changed his posture: rebuild the
            # strategy around who he is now.
            self.team_strategies[team.team_name] = self._generate_team_strategy(
                team, identity, sec)

    def _strategy_for(self, team: Team) -> TeamStrategy:
        """This club's plan, made on first use: a club a person gave up
        mid-career had none and was never managed again."""
        strategy = self.team_strategies.get(team.team_name)
        if strategy is None:
            identity = self.gm_identities.get(team.team_name)
            security = self.gm_security.get(team.team_name)
            if identity is None or security is None:
                league = getattr(self, "_league_ref", None)
                return self._seat_gm(team, list(
                    getattr(league, "teams", None) or [team]))
            strategy = self._generate_team_strategy(team, identity, security)
            self.team_strategies[team.team_name] = strategy
        return strategy

    def _hire_replacement_gm(self, team: Team):
        """Hire a real GM from the free-agent pool after a firing (D20).

        The outgoing GM Staff member returns to the pool; the incoming hire
        comes off it, takes the chair (team.gm_name syncs), and the identity
        is built from his actual attributes. Returns the new Staff, or
        None when the pool is empty (caller falls back to the interim
        identity). Never raises.
        """
        try:
            league = getattr(self, "_league_ref", None)
            pool = list(getattr(league, "free_agent_staff", None) or [])
            cands = [s for s in pool
                     if getattr(s, "role", None) == StaffRole.GENERAL_MANAGER]
            # The outgoing GM goes back on the market.
            old_gm = None
            try:
                for s in list(getattr(team, "staff", None) or []):
                    if getattr(s, "role", None) == StaffRole.GENERAL_MANAGER:
                        old_gm = s
                        break
                if old_gm is None:
                    _nm = getattr(team, "gm_name", "") or ""
                    for s in list(getattr(team, "staff", None) or []):
                        _sn = (f"{getattr(s, 'first_name', '')} "
                               f"{getattr(s, 'last_name', '')}").strip()
                        if _sn and _sn == _nm:
                            old_gm = s
                            break
            except Exception:
                old_gm = None
            if old_gm is not None:
                # P15: AI clubs pay severance too -- one firing
                # mechanic for everyone.
                try:
                    from game_classes import process_staff_severance
                    process_staff_severance(team, old_gm)
                except Exception:
                    pass
                try:
                    team.staff.remove(old_gm)
                except Exception:
                    pass
                try:
                    old_gm.assignment = ""
                    old_gm.current_club = ""
                    old_gm.years_with_team = 0
                    if old_gm not in pool and league is not None:
                        league.free_agent_staff.append(old_gm)
                except Exception:
                    pass
            if not cands or league is None:
                return None
            # Hire the best available: reputation-led, with variety among
            # the top three so the same retread isn't hired everywhere.
            try:
                cands.sort(key=lambda s: int(
                    getattr(s, "reputation", 50) or 50), reverse=True)
            except Exception:
                pass
            try:
                import random as _r
                new_gm = _r.choice(cands[:3])
            except Exception:
                new_gm = cands[0]
            try:
                league.free_agent_staff.remove(new_gm)
            except Exception:
                pass
            try:
                new_gm.assignment = "nhl"
                new_gm.current_club = ""
                new_gm.years_with_team = 0
                team.staff.append(new_gm)
                team.gm_name = (f"{getattr(new_gm, 'first_name', '')} "
                                f"{getattr(new_gm, 'last_name', '')}").strip()
            except Exception:
                pass
            # League news: the hiring is visible.
            try:
                _pend = getattr(self, "_pending_news", None)
                if not isinstance(_pend, list):
                    _pend = self._pending_news = []
                _pend.append(
                    f"The {team.team_name} have hired {team.gm_name} as "
                    f"general manager.")
            except Exception:
                pass
            return new_gm
        except Exception:
            return None
    
    def _fa_valuation_ovr(self, player, team) -> float:
        """Overall an AI club may value a free agent at: its scout
        belief, blended toward the salary-implied overall by the
        bounded salary prior (<=15%, decaying with viewings/games --
        salary_cap_system.salary_prior_weight). Never sealed truth
        for a player the club does not employ. Never raises."""
        try:
            from scouting_profiles import belief_overall_fail_closed
            belief = float(belief_overall_fail_closed(player, team=team))
        except Exception:
            # Fail closed + loud (pass-2 lane C): prior centre,
            # never sealed truth for a free agent.
            import logging
            logging.getLogger(__name__).exception(
                "_fa_valuation_ovr belief failed for %s",
                getattr(player, "full_name", "?"))
            return 70.0
        try:
            from salary_cap_system import salary_prior_weight
            w = salary_prior_weight(player, team)
            salary = float(getattr(getattr(player, "contract", None),
                                   "salary", 0) or 0)
            if w > 0 and salary > 0:
                # Inverse of trade_engine.perceived_salary's curve.
                implied = 56.0 + salary / 250_000.0
                implied = max(belief - 12.0, min(belief + 12.0, implied))
                belief = (1.0 - w) * belief + w * implied
        except Exception:
            pass
        return belief

    def _player_ask(self, player: Player, overall: Optional[float] = None,
                    league=None) -> int:
        """What the player demands: the same asking machinery the user
        faces. Base demand as % of cap scaled by the live cap, plus any
        market-setter premium, floored at $750k. Mirrors
        handle_contract_offer exactly, so the AI and the user negotiate
        against the same player."""
        # Beta11 lane A: asks price off PUBLIC perceived value (market
        # consensus belief + performance + seeded agent noise), never
        # the sealed true overall -- truth-priced asks leaked talent
        # through salary (partial r .47, quartile spread 6.37 ovr).
        # The legacy `overall` argument is ignored for pricing so no
        # caller can reintroduce the leak by passing truth in.
        _pos = getattr(player, "primary_position", "")
        _pos_name = _pos.value if hasattr(_pos, "value") else str(_pos)
        _age = int(getattr(player, "age", 27) or 27)
        # A player can only sign one ELC: a player currently on an ELC
        # asks second-contract money, not the ELC band.
        try:
            _on_elc = bool(getattr(getattr(player, "contract", None),
                                  "entry_level", False))
        except Exception:
            _on_elc = False
        _lg = league if league is not None else getattr(self, "_league_ref",
                                                       None)
        _season = int(getattr(_lg, "season_year", 0) or 0)
        _cap_sys = getattr(self, "_cap_system", None)
        try:
            _cap = _cap_sys.current_cap if _cap_sys is not None \
                else DEFAULT_CAP
        except Exception:
            _cap = DEFAULT_CAP
        # Ask memo: floor/depth/BPA scans price the same ~1,200 FAs
        # repeatedly (55k _player_ask calls in one rollover profile,
        # each re-running belief + scarcity). The ask is a pure
        # function of (player, age, position, ELC, season, cap,
        # market-setter comps, scarcity-by-date, performance line),
        # so key on exactly those inputs; a market-setter signing
        # changes the comps fingerprint and reprices the next star,
        # a new day clears the cache (scarcity/belief move daily).
        _memo_key = None
        try:
            _comps = getattr(_cap_sys, "market_comps", None) or []
            _comp_fp = (len(_comps),
                        sum(int(getattr(c, "aav", 0) or 0)
                            for c in _comps))
            _st = getattr(player, "stats", None)
            _memo_key = (
                getattr(player, "id", None), _age, _pos_name, _on_elc,
                _season, int(_cap), _comp_fp,
                str(getattr(self, "_current_date", "") or ""),
                int(getattr(player, "games_played", 0) or 0),
                int(getattr(player, "points", 0) or 0),
                int(getattr(_st, "games_played", 0) or 0),
                int(getattr(_st, "points", 0) or 0))
            _memo = getattr(self, "_ask_memo", None)
            if not isinstance(_memo, dict):
                _memo = self._ask_memo = {}
            elif len(_memo) > 8192:
                _memo.clear()
            if _memo_key[0] is None:
                _memo_key = None
            else:
                _hit = _memo.get(_memo_key)
                if _hit is not None:
                    return _hit
        except Exception:
            _memo_key = None
        try:
            from salary_cap_system import market_pricing_overall as _mpo
            _ovr100 = int(_mpo(player))
        except Exception:
            _ovr100 = 75
        # Base demand follows the 2026 market-reset bands (superstar
        # 95+ $14-19M, premium 90+ $9-13.5M) -- the same logic the
        # league's contracts were generated on -- expressed as % of cap
        # so it scales, with any market-setter premium on top.
        from salary_cap_system import base_ask_cap_pct as _bad
        _base_pct = _bad(_ovr100, _age, _on_elc, _pos_name, _cap)
        # UFA/RFA scarcity: thin market + many suitors inflates the ask
        # for AI clubs exactly as for the user -- one market.
        _scarc = 1.0
        try:
            from salary_cap_system import fa_market_scarcity as _fms
            _scarc = float(_fms(_lg, _pos_name).get("multiplier", 1.0))
        except Exception:
            _scarc = 1.0
        try:
            if _cap_sys is not None:
                _ask = _cap_sys.demand_for(_base_pct, _ovr100, _pos_name,
                                           _age, _season, scarcity=_scarc)
            else:
                _ask = int(_base_pct * _cap)
        except Exception:
            _ask = int(_base_pct * _cap)
        try:
            from salary_cap_system import league_minimum_salary as _lms
            _ask = max(_ask, int(_lms(_season)))
        except Exception:
            _ask = max(_ask, 850_000)
        if _memo_key is not None:
            try:
                self._ask_memo[_memo_key] = _ask
            except Exception:
                pass
        return _ask

    def _offer_boldness(self, team: Team, strategy: TeamStrategy,
                        player: Player, ovr: float, ask: int,
                        available_budget: int) -> float:
        """How far above (or below) the player's ask this GM bids.

        The ask is what the player demands; the factor is the GM's
        competitive edge, in [0.90, 1.25]. The floor still signs -- the
        handshake accepts at 90% of ask -- so a disciplined GM banks the
        small discount and a bold GM pays real money for it. Boldness is
        never the default; it takes the right circumstances, all
        GM-side:
          - risk tolerance: the core dial. A gambler bids over; a
            cautious GM bids just under.
          - the missing piece: a contender whose #1 need is an impact
            player (85+) pays the overpay to complete the roster.
          - cap comfort: room after the deal invites boldness; a tight
            cap enforces discipline.
          - the seat: never bold under owner warning (the board leash);
            tenured winners stay conservative and trust their read; only
            a hot-seat GM wired to panic reaches out of desperation.
          - rebuilders never win bidding wars for veterans.
        """
        factor = 0.95 + 0.10 * strategy.risk_tolerance  # 0.95 - 1.05
        sec = self.gm_security.get(team.team_name)

        if strategy.priority == ManagementPriority.CONTEND:
            try:
                # Tier-based (Muck 2026-10-01): "impact player" is a tier
                # read (Very good+), not a 1-point overall cutoff.
                from attribute_composites import talent_tier as _tt
                from attribute_composites import tier_index as _tix
                _is_impact = _tix(_tt(ovr)) <= 2
                _needs = strategy.position_needs or []
                _missing = (bool(_needs)
                            and _need_position(player) == _needs[0]
                            and _is_impact)
            except Exception:
                _missing = False
            if _missing:
                factor += 0.08

        try:
            _comfort = available_budget / max(
                1, self._budget_limit_live(team, strategy))
        except Exception:
            _comfort = 0.0
        if _comfort > 0.25:
            factor += 0.05
        elif _comfort < 0.08:
            factor -= 0.05

        if sec is not None:
            if sec.owner_warning:
                # Board leash: no bold offers on the way out.
                factor = min(factor, 1.0)
            elif sec.tenured_winner:
                # Conservative winner: doesn't bid against himself.
                factor -= 0.03
            elif sec.hot_seat:
                _ident = self.gm_identities.get(team.team_name)
                _pr = _ident.pressure_response \
                    if _ident is not None else 0.5
                if _pr >= 0.5:
                    # Desperate and wired to panic: reaches.
                    factor += 0.05

        if strategy.priority == ManagementPriority.REBUILD:
            factor = min(factor, 1.0)

        # GM difficulty: Easy GMs overpay, Elite GMs bid disciplined.
        from gm_difficulty import for_obj as _gmd_for
        factor *= _gmd_for(team).overpay
        return max(0.85, min(1.30, factor))

    def _analytics_offer_multiplier(self, player: Player,
                                    team: Team) -> float:
        """Process-vs-results adjustment to AI contract offers.

        The advanced-metrics read on the player nudges what the AI is
        willing to pay: a snake-bitten driver (elite xGF%, terrible PDO)
        is worth more than his point total says; a passenger riding
        hot percentages (high PDO, weak process) is worth less. The
        nudge scales with the club's analytics_philosophy -- the same
        gate the trade engine uses -- so an old-school room still pays
        for the scoresheet while a progressive room pays for process.
        The league never converges on one formula.

        Bounded to +/-12%: analytics inform the offer, they don't set
        it. The player's ask (Caleb's machinery) remains the anchor.
        Returns 1.0 for goalies without a sample, prospects, and on any
        error.
        """
        try:
            philo = max(0.05, min(0.95, float(
                getattr(team, "analytics_philosophy", 30.0) or 30.0)
                / 100.0))
        except Exception:
            philo = 0.30
        try:
            import advanced_metrics as _am
            from game_classes import PlayerPosition

            def _gp(pl: Any) -> int:
                # Mirror advanced_metrics._stats: authoritative totals
                # live on the Player; .stats is the secondary store.
                g = int(getattr(pl, "games_played", 0) or 0)
                if g:
                    return g
                st = getattr(pl, "stats", None)
                return int(getattr(st, "games_played", 0) or 0)

            mult = 1.0
            is_goalie = (getattr(player, "primary_position", None)
                         == PlayerPosition.GOALIE)
            if is_goalie:
                if _gp(player) >= 15:
                    m = _am.goalie_advanced(player)
                    # Positive GSAx on a mediocre SV%: the process is
                    # better than the results -- pay for the saves.
                    if m.gsax >= 5.0 and m.sv_pct < 0.905:
                        mult += 0.10 * philo * min(
                            1.0, (m.gsax - 5.0) / 15.0 + 0.3)
                    # Negative GSAx behind a shiny SV%: the record is
                    # better than the goaltending -- don't pay for wins.
                    elif m.gsax <= -5.0 and m.sv_pct >= 0.905:
                        mult -= 0.08 * philo * min(
                            1.0, (-m.gsax - 5.0) / 15.0 + 0.3)
            else:
                if _gp(player) >= 20:
                    m = _am.skater_advanced(player)
                    # Snake-bitten driver: elite process, no luck.
                    if m.pdo < 0.995 and m.xgf_pct >= 52.0:
                        mult += 0.12 * philo * min(
                            1.0, (0.995 - m.pdo) * 60.0
                            + (m.xgf_pct - 52.0) * 0.08)
                    # Passenger: percentages doing the heavy lifting.
                    elif m.pdo > 1.015 and m.xgf_pct <= 48.0:
                        mult -= 0.10 * philo * min(
                            1.0, (m.pdo - 1.015) * 60.0
                            + (48.0 - m.xgf_pct) * 0.08)
            return max(0.88, min(1.12, mult))
        except Exception:
            return 1.0

    def _evaluate_free_agency(self, team: Team, strategy: TeamStrategy,
                             free_agents: List[Player], current_date: date) -> List[AIDecision]:
        """Evaluate free agent signings for a team"""
        decisions = []
        
        if not strategy.position_needs or not free_agents:
            return decisions
        
        # Available budget on the gate-charge basis (buried + dead cap
        # already spent), budget re-priced to the live cap era.
        try:
            available_budget = self._spendable(team, strategy)
        except Exception:
            available_budget = 0
        # Forward book: money reserved for the franchise core's upcoming
        # raises is not UFA money. In a cap crunch there is no shopping.
        _fplan = self._ext_plans.get(team.team_name)
        if _fplan is not None:
            if _fplan.crunch:
                return decisions
            available_budget -= int(_fplan.reserved)
        
        if available_budget < 1_000_000:  # Need at least 1M available
            return decisions
        
        # Find suitable free agents. overall_rating() is computed ONCE per FA
        # here and threaded through: this runs per team per week, and the
        # old code recomputed it up to 4x per FA (sort key, priority x2,
        # offer details).
        suitable_fas = []
        # PERF (Muck 2026-10-03): pre-filter by position/age (cheap),
        # sort by overall, take top 80 BEFORE the expensive _player_ask()
        # calls (~50ms each). Was scanning all 1000+ FAs per team (14s).
        _prefiltered = [
            fa for fa in free_agents
            if _need_position(fa) in strategy.position_needs
            and not (strategy.prefer_youth and fa.age > strategy.max_roster_age)
            and not (strategy.prefer_experience and fa.age < strategy.min_roster_age)
        ]
        # Beta11 lane A: the shortlist itself is a valuation -- rank by
        # this club's scout belief (plus the bounded salary prior),
        # not sealed truth, or the AI targets true talent its scouts
        # never identified.
        try:
            _prefiltered.sort(
                key=lambda p: self._fa_valuation_ovr(p, team),
                reverse=True)
        except Exception:
            pass
        for fa in _prefiltered[:80]:
            # 1-year CBA re-signing ban after a buyout: not even considered
            try:
                from buyout_window import buyout_re_sign_banned as _banned
                if _banned(fa, getattr(team, "team_name", ""),
                           current_date):
                    continue
            except Exception:
                pass
            # Tier-quantized (Muck 2026-10-01): the AI targets what the
            # human sees. raw_ovr feeds the shared player-demand
            # machinery (same ask the user faces); ovr below is the
            # quantized gauge for AI evaluation (sort, boldness, NTC).
            raw_ovr = fa.overall_rating()
            # Beta11 lane A: evaluation gauge = club belief blended
            # with the bounded, decaying salary prior (<=15%), then
            # tier-quantized as before. raw_ovr no longer feeds the
            # ask (perceived pricing) or the gauge.
            try:
                from attribute_composites import tier_proxy_overall as _tpo
                ovr = _tpo(self._fa_valuation_ovr(fa, team))
            except Exception:
                ovr = self._fa_valuation_ovr(fa, team)
            # The offer: the player's ask, scaled by how bold this
            # GM is feeling -- his risk tolerance, the seat he's in,
            # whether this is the missing piece, and how comfortable
            # the cap is. No artificial ceiling on any UFA, Euro
            # imports included: the AI may bid anything from just
            # under the ask to a real overpay. Whether the player
            # ACCEPTS is decided realistically at execution time.
            ask = self._player_ask(fa, raw_ovr)
            boldness = self._offer_boldness(team, strategy, fa, ovr,
                                           ask, available_budget)
            # Analytics read: a progressive room pays for process
            # (elite xGF%, terrible PDO) and discounts passengers
            # riding hot percentages; an old-school room pays the
            # scoresheet. Bounded, philosophy-gated.
            offer = int(ask * boldness
                        * self._analytics_offer_multiplier(fa, team))
            # Owner cash budget (Eastside): the offer must fit BOTH
            # the cap budget AND the owner's wallet. A GM who has
            # already burned the bonus budget can't keep spending.
            try:
                _cash_left = team.player_budget_remaining()
                if offer > _cash_left:
                    continue
            except Exception:
                pass
            if offer <= available_budget:
                suitable_fas.append((fa, offer, ovr, boldness))

        # Best affordable player at a need first: talent tier, then this
        # club's own scouting (one tier spans 54-75), then price. Ranking by rating per dollar sent every club to
        # the bargain bin: on Jul 1 a team with $27.8M of room bid on a
        # 59 while no 70+ free agent in the league drew an offer.
        suitable_fas.sort(key=lambda x: (
            -x[2], -self._fa_valuation_ovr(x[0], team), x[1]))

        # Interest threshold moves with the GM's seat: a hot-seat GM chases
        # more targets -- but only as far as his personality bends under
        # pressure. A patient builder on the hot seat barely lowers his
        # standards; a GM under owner warning stops spending entirely (the board won't
        # approve splurges); a tenured winner waits for the right one.
        sec = self.gm_security.get(team.team_name)
        interest_threshold = 0.6
        if sec is not None:
            _ident = self.gm_identities.get(team.team_name)
            _pr = _ident.pressure_response if _ident is not None else 0.5
            if sec.owner_warning:
                interest_threshold = 0.75
            elif sec.hot_seat:
                interest_threshold = 0.6 - 0.15 * _pr
            elif sec.tenured_winner:
                interest_threshold = 0.72

        # Make offers to top candidates
        for fa, offer, ovr, boldness in suitable_fas[:3]:  # Top 3 candidates
            priority_score = self._calculate_fa_priority(fa, strategy, team, ovr)

            if priority_score > interest_threshold:
                # Signing bonus: how we make signings competitive. A GM
                # who really wants the player front-loads cash -- up to
                # 30% of the AAV for a must-have piece, scaling with
                # priority and boldness. Gated by the owner's remaining
                # cash budget (no unlimited bonuses).
                bonus = 0
                try:
                    _cash = team.player_budget_remaining()
                    if _cash > 0 and priority_score >= 0.7:
                        _want = min(0.30, 0.10 + 0.20 * priority_score
                                    * min(1.2, boldness))
                        bonus = int(offer * _want)
                        bonus = min(bonus, _cash)
                        # Round to clean numbers
                        bonus = (bonus // 100_000) * 100_000
                except Exception:
                    bonus = 0
                # Budget is spent by each offer in this evaluation
                # (2026-12-29 cap audit): available_budget was never
                # decremented, so the top-3 offers each fit the SAME
                # room and September signings stacked 2-3x the room
                # the GM actually had. AAV = salary + signing bonus.
                if offer + bonus > available_budget:
                    continue
                available_budget -= offer + bonus
                decision = AIDecision(
                    team_name=team.team_name,
                    decision_type="free_agent_offer",
                    target_player=fa,
                    offer_details={
                        "salary": offer,
                        "term": self._determine_contract_length(fa, strategy, perceiver_team=team),
                        "no_trade_clause": ovr > 81,  # RE-ANCHOR -4
                        "signing_bonus": bonus,
                    },
                    priority_score=priority_score,
                    reasoning=(f"Addresses {fa.primary_position.value} need, "
                               f"fits strategy"
                               + (" -- bold bid for the missing piece"
                                  if boldness >= 1.10 else "")
                               + (f" -- ${bonus:,} bonus"
                                  if bonus > 0 else "")),
                    timestamp=current_date
                )
                decisions.append(decision)
        
        return decisions
    
    def _sell_pressure(self, team: Team, identity, strategy,
                       current_date: date) -> float:
        """0.0-1.0 pressure to sell (panic or pragmatism).

        A dynamic reflection of five things, per Chris:
        1. GM personality + skill: impatient, pressure-reactive GMs panic;
           skilled GMs (high gm_ability01) hold for value; loyal GMs won't
           dump "their guys" cheap.
        2. Team need state: glaring holes with no internal fix push a GM
           to sell from strength; a complete roster feels no urge.
        3. Performance: losing streaks and falling out of the playoff
           picture raise the temperature; overachieving cools it.
        4. Situation: a star's season-ending injury, a cap crunch, or a
           trade request forces the GM's hand (rational, not panic).
        5. Long-term ambitions: a closing window says "sell before the
           value evaporates"; a rebuild timeline says "wait for the
           deadline premium."

        Returns 0.0 (stone hands -- hold everything) to 1.0 (full panic --
        sell at a discount, move core pieces).
        """
        try:
            from ai_extension_planning import gm_ability01 as _ability
            skill = float(_ability(identity))
        except Exception:
            skill = 0.5
        try:
            patience = float(getattr(identity, "patience", 0.5) or 0.5)
            pr = float(getattr(identity, "pressure_response", 0.5) or 0.5)
            loyalty = float(getattr(identity, "loyalty", 0.5) or 0.5)
            aggression = float(getattr(identity, "aggression", 0.5) or 0.5)
        except Exception:
            patience, pr, loyalty, aggression = 0.5, 0.5, 0.5, 0.5

        pressure = 0.0
        league = getattr(self, "_league_ref", None)

        # --- 3. Performance ------------------------------------------------
        try:
            standings = getattr(league, "standings", None) or {}
            tname = getattr(team, "team_name", "")
            st = standings.get(tname, {}) if isinstance(standings, dict) else {}
            w = int(st.get("W", 0) or 0)
            l = int(st.get("L", 0) or 0)
            otl = int(st.get("OTL", 0) or st.get("OT", 0) or 0)
            gp = w + l + otl
            if gp >= 10:
                win_pct = w / gp
                # Below .450 with real games played: the season is slipping
                if win_pct < 0.450:
                    pressure += 0.30 * min(1.0, (0.450 - win_pct) / 0.20)
                elif win_pct > 0.600:
                    pressure -= 0.15  # winning cures everything
            # Losing streak: the room is spiraling
            streak = 0
            try:
                streak = _losing_streak(team, league)
            except Exception:
                pass
            if streak >= 5:
                pressure += 0.15 * min(1.0, streak / 10.0)
        except Exception:
            pass

        # --- 4. Situation ---------------------------------------------------
        try:
            # Star injured long-term: the season may be lost
            _star_down = False
            for p in (getattr(team, "roster", None) or []):
                try:
                    if (bool(getattr(p, "is_injured", False))
                            and int(getattr(p, "games_remaining_injured", 0)
                                    or 0) >= 20
                            and float(p.overall_rating()) >= 85):
                        _star_down = True
                        break
                except Exception:
                    continue
            if _star_down:
                pressure += 0.20
            # Trade request: someone HAS to move
            for p in (getattr(team, "roster", None) or []):
                if bool(getattr(p, "transfer_requested", False)):
                    pressure += 0.10
                    break
        except Exception:
            pass

        # --- 2. Need state ---------------------------------------------------
        try:
            needs = list(getattr(strategy, "position_needs", None) or [])
            if len(needs) >= 2:
                # Multiple holes, no internal fix: sell from strength
                pressure += 0.10
        except Exception:
            pass

        # --- 5. Long-term ambitions -------------------------------------------
        try:
            # Window check: core age. A contender whose core is 33+ should
            # sell before the value evaporates (smart, not panic).
            _core_ages = []
            for p in (getattr(team, "roster", None) or []):
                try:
                    if float(p.overall_rating()) >= 82:
                        _core_ages.append(int(getattr(p, "age", 27) or 27))
                except Exception:
                    continue
            if _core_ages:
                _avg_core = sum(_core_ages) / len(_core_ages)
                if _avg_core >= 33:
                    pressure += 0.15
            # Rebuild timeline: an early-rebuild GM waits for the deadline
            # premium; a late-rebuild GM (timeline almost done) feels heat.
            _tl = int(getattr(strategy, "rebuilding_timeline", 0) or 0)
            if _tl >= 4:
                pressure -= 0.10  # years away -- no rush
        except Exception:
            pass

        # --- 1. Personality + skill modulation ---------------------------------
        # Impatient + pressure-reactive: amplifies everything above.
        # Patient + skilled: dampens it. Loyalty: won't dump his guys.
        _amp = (0.6 + 0.8 * (1.0 - patience) * (0.5 + 0.5 * pr))
        _damp = (0.7 + 0.6 * skill) * (0.8 + 0.4 * loyalty)
        pressure = pressure * _amp / _damp
        # Aggression adds a restless edge: aggressive GMs churn more.
        pressure += 0.05 * aggression

        return max(0.0, min(1.0, pressure))

    def _trade_sell_candidates(self, team: Team, strategy: TeamStrategy,
                               pressure: float):
        """Players the AI is willing to shop; the pool widens with pressure.

        0.00-0.40: veterans 28+ at Good-tier or better -- the classic
                   rebuild sell. (Muck 2026-10-01 tier gauge.)
        0.40-0.70: + expensive underperformers 25+ and anyone who asked
                   out -- a pressured GM moves money, not just age.
        0.70-1.00: + core pieces on big deals. Never the franchise
                   cornerstone: the top-2 by OVR are untouchable even in
                   full panic. A real GM doesn't trade McDavid at 2am.
        """
        try:
            from attribute_composites import talent_tier as _tt
            from attribute_composites import tier_index as _tix

            def _good_enough(p):
                try:
                    return _tix(_tt(p.overall_rating())) <= 3
                except Exception:
                    return p.overall_rating() > 75
        except Exception:
            def _good_enough(p):
                try:
                    return p.overall_rating() > 75
                except Exception:
                    return False

        def _ovr(p):
            try:
                return float(p.overall_rating())
            except Exception:
                return 0.0

        roster = list(getattr(team, "roster", None) or [])
        # Franchise cornerstones: never shopped, at any pressure.
        _by_ovr = sorted(roster, key=_ovr, reverse=True)
        _untouchable = {id(p) for p in _by_ovr[:2]}

        cands = []
        for p in roster:
            try:
                if id(p) in _untouchable:
                    continue
                if bool(getattr(p, "on_waivers", False)):
                    continue
                try:
                    import ir_system as _irs
                    if _irs.is_on_any_ir(p):
                        continue
                except Exception:
                    pass
                age = int(getattr(p, "age", 27) or 27)
                ovr = _ovr(p)
                if not _good_enough(p):
                    continue
                # Tier 1: veteran sell.
                if age > 28:
                    cands.append((0, -ovr, p))
                    continue
                # Tier 2: expensive underperformer / trade request.
                if pressure >= 0.40:
                    try:
                        _hit = int(getattr(getattr(p, "contract", None),
                                           "salary", 0) or 0)
                    except Exception:
                        _hit = 0
                    _requested = bool(getattr(p, "transfer_requested", False))
                    if _requested or (age >= 25 and _hit >= 4_000_000
                                      and ovr < 82):
                        cands.append((1, -ovr, p))
                        continue
                # Tier 3: core piece on a big deal (panic only).
                if pressure >= 0.70 and ovr >= 82:
                    try:
                        _hit = int(getattr(getattr(p, "contract", None),
                                           "salary", 0) or 0)
                    except Exception:
                        _hit = 0
                    if _hit >= 6_000_000:
                        cands.append((2, -ovr, p))
            except Exception:
                continue
        # Veterans first, then the pricier gambles; best OVR first inside
        # each tier.
        # Rolling planner ordering within each tier: steepest
        # projected decline, expiring deal, and a ready prospect
        # behind him shop first. Pool membership is unchanged.
        _plan = getattr(self, "_squad_plans", {}).get(
            getattr(team, "team_name", ""))
        def _sell_key(c):
            p = c[2]
            extra = 0.0
            try:
                import ai_squad_planner as _asp
                if _asp.planner_enabled() and _plan is not None:
                    _bel = _asp.perceived_ovr(p, team)
                    extra -= (_bel - _asp.project_ovr(
                        p, 2, team, belief=_bel)) * 0.5
                    extra -= 1.0 if int(getattr(
                        getattr(p, "contract", None),
                        "years_remaining", 0) or 0) <= 1 else 0.0
                    extra -= 1.5 * _plan.blocking(p)
            except Exception:
                pass
            return (c[0], c[1] + extra)
        cands.sort(key=_sell_key)
        return [c[2] for c in cands]

    def _evaluate_trades(self, team: Team, strategy: TeamStrategy,
                        all_teams: List[Team], current_date: date,
                        identity=None) -> List[AIDecision]:
        """Evaluate potential trades for a team.

        Selling is driven by _sell_pressure(): a dynamic 0-1 gauge of GM
        personality + skill, need state, performance, situation, and
        long-term ambitions. Pressure widens the sell pool (veterans ->
        expensive underperformers -> core pieces), quickens the cadence,
        and -- for low-skill, pressure-reactive GMs -- discounts the ask.
        Skilled, patient GMs hold for value. No fixed volume targets: the
        cadence is a dynamic cap and the market's own guards bound it
        further.
        """
        decisions = []

        if strategy.trade_preference == TradePreference.INACTIVE:
            return decisions

        try:
            pressure = (float(self._sell_pressure(team, identity, strategy,
                                                 current_date))
                        if identity is not None else 0.3)
        except Exception:
            pressure = 0.3
        pressure = max(0.0, min(1.0, pressure))

        # Valuation: the panic discount. Skilled GMs hold for value until
        # real panic; low-skill, pressure-reactive GMs sell at a discount.
        try:
            from ai_extension_planning import gm_ability01 as _ability
            skill = (float(_ability(identity))
                     if identity is not None else 0.5)
        except Exception:
            skill = 0.5
        discount = 0.0
        if pressure >= 0.60:
            discount = 0.30 * (pressure - 0.60) / 0.40  # up to 30%
            if skill >= 0.70 and pressure < 0.85:
                discount = 0.0  # skilled GM holds for value

        # Cadence: dynamic cap, not a target. 1 listing when calm, up to
        # 4 in full panic.
        max_shops = 1 + int(pressure * 3.0)

        # Look for trade opportunities based on strategy
        if strategy.priority == ManagementPriority.REBUILD:
            sellers = self._trade_sell_candidates(team, strategy, pressure)
            for veteran in sellers[:max_shops]:
                trade_decision = self._create_veteran_trade_offer(
                    veteran, team, strategy, current_date,
                    ask_discount=discount)
                if trade_decision:
                    decisions.append(trade_decision)

        elif strategy.priority == ManagementPriority.CONTEND:
            # Look to acquire impact players
            if strategy.position_needs:
                target_decision = self._create_acquisition_offer(team, strategy, all_teams, current_date)
                if target_decision:
                    decisions.append(target_decision)
            # A struggling contender (high pressure) also sells from the
            # margins: expensive underperformers fund the fix.
            if pressure >= 0.55:
                sellers = self._trade_sell_candidates(team, strategy,
                                                      pressure)
                for veteran in sellers[:max(1, max_shops - 1)]:
                    trade_decision = self._create_veteran_trade_offer(
                        veteran, team, strategy, current_date,
                        ask_discount=discount)
                    if trade_decision:
                        decisions.append(trade_decision)

        return decisions
    
    def _evaluate_roster_moves(self, team: Team, strategy: TeamStrategy,
                              current_date: date) -> List[AIDecision]:
        """Evaluate internal roster moves (call-ups, send-downs)"""
        decisions = []
        
        if not hasattr(team, 'ahl_roster') or not hasattr(team, 'prospects'):
            return decisions
        
        # Look for prospects ready for promotion. Tier-based (Muck
        # 2026-10-01): Good-tier or better reads "NHL-ready", like the
        # human's gauge.
        if hasattr(team, 'prospects'):
            try:
                from attribute_composites import talent_tier as _tt_p
                from attribute_composites import tier_index as _tix_p
                ready_prospects = [p for p in team.prospects
                                   if p.age >= 20
                                   and _tix_p(_tt_p(p.overall_rating())) <= 3]
            except Exception:
                ready_prospects = [p for p in team.prospects
                                   if p.age >= 20
                                   and p.overall_rating() > 70]
            
            # Rolling planner: promote by perceived pipeline value /
            # ETA into a projected open chair first (minutes budget),
            # not list order.
            _plan = getattr(self, "_squad_plans", {}).get(team.team_name)
            _prio = {}
            try:
                import ai_squad_planner as _asp
                if _asp.planner_enabled() and _plan is not None:
                    ready_prospects.sort(
                        key=lambda q: _asp.prospect_value(q, team),
                        reverse=True)
                    for q in ready_prospects:
                        _bonus = 0.15 if (
                            _asp.prospect_eta(q, team) <= 1
                            and _plan.open_spots_plus1.get(
                                _asp.group_of(q), 0.0) >= 1.0) else 0.0
                        _prio[id(q)] = 0.7 + _bonus
            except Exception:
                pass
            for prospect in ready_prospects[:2]:  # Limit promotions
                decision = AIDecision(
                    team_name=team.team_name,
                    decision_type="promote_prospect",
                    target_player=prospect,
                    offer_details={"from": "prospects", "to": "ahl_roster"},
                    priority_score=_prio.get(id(prospect), 0.7),
                    reasoning=f"Prospect ready for AHL promotion",
                    timestamp=current_date
                )
                decisions.append(decision)
        
        return decisions
    
    # Potential-grade -> signing desirability (0..1). A user signs his
    # blue-chips early; the AI reads the same grades.
    # Fresh-audit lane B: C+/C-/D+ were missing and fell through to
    # the 0.30 default (= C), so a C+ signed like a C and a D+ signed
    # like a C too.  All twelve rungs defined, monotonic A+ -> F
    # (see grade_ladder.GRADES); existing values unchanged.
    _GRADE_SIGNING_DESIRE = {
        "A+": 0.95, "A": 0.90, "A-": 0.80,
        "B+": 0.62, "B": 0.55, "B-": 0.45,
        "C+": 0.375, "C": 0.30, "C-": 0.25,
        "D+": 0.20, "D": 0.15, "F": 0.10,
    }

    def _evaluate_prospect_signings(self, team: Team, strategy: TeamStrategy,
                                    identity: GMIdentity, sec: GMJobSecurity,
                                    current_date: date) -> List[AIDecision]:
        """Decide which drafted rookies deserve an ELC right now.

        A prospect gets signed when he deserves it -- top grades, NHL-ready
        production, fills a real roster hole -- or when he needs it: his
        rights expire within a season and the club would lose the asset for
        nothing. Signing urgency comes from the GM's identity: patient
        developers lock up talent early, hot-seat GMs rush help, tenured
        winners can afford to wait.
        """
        decisions = []
        league = getattr(self, "_league_ref", None)
        if league is None:
            return decisions
        prospects = getattr(team, "prospects", None) or []
        if not prospects:
            return decisions
        try:
            season_year = int(getattr(league, "season_year", current_date.year))
        except (TypeError, ValueError):
            season_year = current_date.year

        urgency = signing_urgency(identity, sec)
        # Urgent GMs sign at 0.40, patient-at-rest GMs need 0.75.
        threshold = 0.75 - 0.35 * urgency

        # Rolling planner: sign in perceived-value rank order (not
        # list order); hoarding cost lowers the bar and raises the
        # per-pass cap so an over-target pipeline is worked down.
        _plan = None
        try:
            import ai_squad_planner as _asp
            if _asp.planner_enabled():
                _plan = getattr(self, "_squad_plans", {}).get(
                    team.team_name)
                if _plan is None:
                    _plan = _asp.build_plan(
                        team, season_year=season_year, strategy=strategy)
                    self._squad_plans[team.team_name] = _plan
        except Exception:
            _plan = None
        _max_sign = 2
        if _plan is not None:
            threshold -= 0.25 * _plan.hoarding_cost
            _max_sign = 2 + (2 if _plan.pipeline_excess >= 4
                             else 1 if _plan.pipeline_excess > 0 else 0)
            prospects = sorted(
                prospects,
                key=lambda q: _plan.sign_rank.get(id(q), 10 ** 6))

        for p in prospects:
            try:
                _pc = getattr(p, "contract", None)
                if _pc is not None and int(
                        getattr(_pc, "years_remaining", 0) or 0) > 0:
                    continue  # already signed to a live deal
                if getattr(p, "rights_team", "") != team.team_name:
                    continue  # not our rights
                if getattr(p, "retired", False):
                    continue

                # Signing club's own belief grade (its report/entry,
                # else consensus) -- not the global grade.
                try:
                    from scouting_profiles import \
                        perceived_potential_grade as _ppg_sign
                    grade = _ppg_sign(p, team=team) or "C"
                except Exception:
                    grade = "C"
                # Unknown label -> F-level desire, not a silent C.
                deserve = self._GRADE_SIGNING_DESIRE.get(grade, 0.10)
                try:
                    from attribute_composites import talent_tier as _tt_e
                    from attribute_composites import tier_index as _tix_e
                    _tidx = _tix_e(_tt_e(p.overall_rating()))
                except Exception:
                    _tidx = 4
                age = int(getattr(p, "age", 20) or 20)
                # NHL-ready now: a user burns the ELC year for real help.
                # Tier-based (Muck 2026-10-01): Very good+ / Good bands.
                if _tidx <= 2 and age >= 20:
                    deserve = min(1.0, deserve + 0.20)
                elif _tidx == 3 and age >= 20:
                    deserve = min(1.0, deserve + 0.10)
                # Fills a positional hole on the big club.
                if _need_position(p) in strategy.position_needs \
                        and p.overall_rating() >= 68:
                    deserve = min(1.0, deserve + 0.15)

                # Rights clock: losing a prospect for nothing is malpractice.
                expiry = getattr(p, "rights_expiry_year", 0) or 0
                years_left = (expiry - season_year) if expiry else 99
                need = 1.0 if years_left <= 1 else (0.45 if years_left == 2 else 0.0)

                score = max(deserve, need)
                if _plan is not None:
                    try:
                        import ai_squad_planner as _asp2
                        _rank = _plan.sign_rank.get(id(p), 10 ** 6)
                        # Top of the pipeline under hoarding pressure,
                        # a ready prospect with an open chair, and a
                        # prospect about to decay unsigned all sign
                        # sooner; the stale tail does not get the bonus
                        # (it is released instead, below).
                        if _rank < 6:
                            score += 0.15 * _plan.hoarding_cost
                        if (_asp2.prospect_eta(p, team) <= 1
                                and _plan.open_spots_plus1.get(
                                    _asp2.group_of(p), 0.0) >= 1.0):
                            score += 0.10
                        if _rank < _asp2.PIPELINE_TARGET_TOTAL:
                            score += 0.5 * _asp2.unsigned_decay(p)
                    except Exception:
                        pass
                if score < threshold:
                    continue

                reason = ("Rights expire soon -- sign or lose the asset"
                          if need >= score and need >= 0.9
                          else f"Top prospect ({grade}) ready to turn pro")
                decisions.append(AIDecision(
                    team_name=team.team_name,
                    decision_type="sign_prospect",
                    target_player=p,
                    offer_details={"elc": True, "score": round(score, 2),
                                   "rights_years_left": years_left},
                    priority_score=round(score, 2),
                    reasoning=f"{identity.gm_name}: {reason}",
                    timestamp=current_date,
                ))
                if len(decisions) >= _max_sign:
                    break
            except Exception:
                continue

        # Pipeline discipline: release the stale tail above target
        # (non-tender). Offseason normally; severe hoarding any time.
        # Bounded 2/pass. Execution mirrors the rights-expiry UFA
        # path (clear rights, FA pool) in _execute_decisions.
        if _plan is not None and _plan.release_ids and (
                current_date.month in (6, 7, 8)
                or _plan.hoarding_cost >= 0.5):
            _by_id = {id(q): q for q in prospects}
            for _rid in _plan.release_ids[:2]:
                _rp = _by_id.get(_rid)
                if _rp is None:
                    continue
                decisions.append(AIDecision(
                    team_name=team.team_name,
                    decision_type="release_prospect_rights",
                    target_player=_rp,
                    offer_details={"hoarding_cost": _plan.hoarding_cost,
                                   "unsigned_n": _plan.unsigned_n},
                    priority_score=0.5,
                    reasoning=(f"Pipeline discipline: "
                               f"{_plan.unsigned_n} unsigned over "
                               f"target, stale tail non-tendered"),
                    timestamp=current_date,
                ))

        return decisions

    def _execute_free_agent_signing(self, team: Team, decision: "AIDecision",
                                      league) -> bool:
        """Execute one AI free-agent signing end-to-end.

        Same rulebook as the user/MP paths: draft lock, 23-man roster
        limit, league-minimum salary, a live budget re-check (not the
        evaluation-time number), and the 6-year external max from the new
        CBA. The handshake is realistic: the player weighs the offer
        against the SAME asking machinery the user faces (cap-relative
        base demand plus any market-setter premium, floored at $750k).
        At 90%+ of his ask he signs; at 70-90% the AI meets the ask when
        the budget allows, otherwise the player walks; below 70% he walks
        outright. The AI may offer anything from the minimum to its full
        cap room -- selectivity lives in WHICH players get offers
        (priority threshold, needs, budget), not in an artificial
        ceiling. The rivalry transfer hooks fire so the ledger can't go
        stale: his personal beefs follow him to the new room.
        Returns True when a signing completed.
        """
        p = getattr(decision, "target_player", None)
        details = getattr(decision, "offer_details", None) or {}
        if p is None:
            return False
        try:
            # Still on the market?
            fa_pool = getattr(league, "free_agents", None)
            if not isinstance(fa_pool, list) or not _contains_identity(fa_pool, p):
                return False
            # Draft lock: shared rule, no sidestepping the draft.
            try:
                from draft_generator import player_locked_by_draft as _locked
                if _locked(p):
                    return False
            except Exception:
                pass
            # A real hole: roster room and the position still a need.
            roster = getattr(team, "roster", None) or []
            if len(roster) >= 23:
                return False
            strategy = self.team_strategies.get(team.team_name)
            if strategy is None or \
                    _need_position(p) not in \
                    (strategy.position_needs or []):
                return False
            # Terms: 6-year external max (new CBA). The offer itself may be
            # anything from the minimum to the full cap room.
            offered = int(details.get("salary", 0) or 0)
            years = max(1, min(6, int(details.get("term", 1) or 1)))
            # The handshake: what would he take? The SAME asking
            # machinery the user faces, so the AI and the user negotiate
            # against the same player.
            _ask = self._player_ask(p, league=league)
            # L4 wire (Muck 2026-10-02): fanbase buzz moves the handshake.
            # A player who wants to play in front of a buzzing building
            # signs a little cheaper; one being asked to brave a toxic
            # market needs overpaying. Subtle (0.95-1.05), memory-aware.
            # Mirrors the user path (contract_appeal's buzz reasons).
            try:
                from fan_narratives import fa_appeal_mult as _fam
                _buzz = float(_fam(team) or 1.0)
                _buzz = max(0.90, min(1.10, _buzz))
                if _buzz != 1.0:
                    _ask = _ask / _buzz
            except Exception:
                pass
            # Where he'd live moves it too, as it does for the user.
            try:
                from where_to_live import ask_mult as _place_ask
                _ask = _ask * _place_ask(p, team)
            except Exception:
                pass
            # The user's rulebook, without a counter loop: 90%+ of ask
            # signs on the spot; 70-90% is the counter zone, where the AI
            # meets the ask when the budget allows and walks otherwise;
            # below 70% the player is insulted and walks outright.
            if offered >= 0.9 * _ask:
                salary = offered
            elif offered >= 0.7 * _ask:
                salary = _ask
            else:
                return False
            try:
                from salary_cap_system import league_minimum_salary as _min_fn
                _floor = _min_fn(getattr(league, "season_year", None))
            except Exception:
                _floor = 850_000
            if salary < _floor:
                return False
            # Live re-check on the gate-charge basis: salary + signing
            # bonus must fit the tighter of cap headroom and budget
            # room (buried/dead money already spent).
            _bonus_pre = int(details.get("signing_bonus", 0) or 0)
            try:
                if salary + _bonus_pre > self._spendable(team, strategy):
                    return False
            except Exception:
                return False
            # UFA consideration period (Muck 2026-10-02): no more instant
            # AI signings either. A qualifying, affordable offer becomes a
            # bid; the player picks the most appealing one when the window
            # closes. (Salary-floor compliance below keeps its instant
            # path -- that's a league rule, not a bidding war.)
            try:
                import ufa_consideration as _uc
                _bonus = int(details.get("signing_bonus", 0) or 0)
                # Owner budget gate: the bonus must fit the remaining cash.
                if _bonus > 0:
                    try:
                        if not team.can_afford_bonus(_bonus):
                            _bonus = 0
                    except Exception:
                        _bonus = 0
                _bid = _uc.submit_ufa_offer(
                    None, league, p, team, salary, years, is_user=False,
                    signing_bonus=_bonus)
                if _bid is not None:
                    return True
            except Exception:
                pass
            # Instant fallback below must never sign a player with a
            # live consideration window (someone else's bid is on the
            # table and submit just failed): that preempts the open
            # bidding the consideration period exists to protect.
            if getattr(p, "id", None) in _live_bid_ids(league):
                return False
            # The handshake: offer is estimated market value -- accepted.
            p.salary = salary
            p.contract_years = years
            # A new SPC starts with no retained salary, same as every path.
            try:
                import trade_engine as _te_clr
                _te_clr.clear_retention_state(p)
            except Exception:
                pass
            _contract = getattr(p, "contract", None)
            if _contract is not None:
                from salary_cap_system import reset_contract_terms
                reset_contract_terms(p)
                _contract.salary = salary
                _contract.signing_bonus = 0  # new deal: no stale bonus rides along
                _contract.years_remaining = years
                if details.get("no_trade_clause"):
                    try:
                        import trade_engine as _te2
                        if _te2.clause_eligible(p):
                            _te2.apply_clause_to_contract(
                                _contract, "ntc", 10, player=p)
                    except Exception:
                        pass
            _remove_identity(fa_pool, p)
            team.add_player(p, "roster")
            try:
                import decision_journal as _dj
                _dj.record_signing(
                    league, team, p, salary, years,
                    source='ai_team_management._execute_free_agent_signing',
                    asking=_ask or 0)
            except Exception:
                pass
            # Rivalry lifecycle: a signing is a transfer.
            try:
                from reputation_system import on_player_transfer as _opt
                _rivs = getattr(league, "rivalries", None)
                if isinstance(_rivs, list):
                    _opt(_rivs, p, from_team=None, to_team=team)
            except Exception:
                pass
            # Dressing room: AI rooms react to WHO arrives, same as the
            # user's room -- even playing field.
            try:
                _dr_arr = importlib.import_module("dressing_room")
                _dr_arr.cascade_on_arrival(team, p, how="signing")
            except Exception:
                pass
            # Market feedback: Caleb's market engine learns from EVERY
            # signing, not just the user's. register_signing keeps only
            # true market-setters (star + top-5 AAV) as comps; those comps
            # feed market_premium, which is exactly what the handshake's
            # _player_ask prices in. So a bold AI overpay for a star
            # raises the next star's ask -- offers change the league.
            # The human fallout lands on AI GMs exactly like the user:
            # overpay verdict, fan beef, GM rep, GM-GM heat.
            _set_market = False
            try:
                _cap_sys2 = getattr(league, "salary_cap_system", None)
                if _cap_sys2 is not None:
                    _p2 = getattr(p, "primary_position", "")
                    _pn2 = _p2.value if hasattr(_p2, "value") else str(_p2)
                    # As the league sees him, like every other signing.
                    from scouting_profiles import belief_overall_fail_closed
                    _ovr100b = int(round(belief_overall_fail_closed(p)))
                    _set_market = bool(_cap_sys2.register_signing(
                        getattr(p, "full_name", "Unknown"), salary,
                        _ovr100b, _pn2,
                        int(getattr(p, "age", 27) or 27),
                        int(getattr(league, "season_year", 0) or 0)))
            except Exception:
                pass
            try:
                from reputation_system import evaluate_contract_decision \
                    as _ecd
                _cd = _ecd(p, salary, _ask, team=team, league=league,
                           market_setter=bool(_set_market))
            except Exception:
                _cd = {}
            # Stories queue on the manager; the app flushes them into the
            # news feed with today's date (the manager holds no app ref).
            try:
                _pname = getattr(p, "full_name", "Unknown")
                _stories = [
                    f"The {team.team_name} have signed {_pname} to a "
                    f"{years}-year contract."]
                if _set_market:
                    _stories.append(
                        f"{_pname}'s ${salary:,} deal sets the market -- "
                        f"comparable stars will demand more.")
                if isinstance(_cd, dict) and _cd.get("story"):
                    _stories.append(_cd["story"])
                _pend = getattr(self, "_pending_news", None)
                if not isinstance(_pend, list):
                    _pend = self._pending_news = []
                _pend.extend(_stories)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _execute_contract_extension(self, team: Team, decision: "AIDecision",
                                      league) -> bool:
        """Execute one AI contract extension end-to-end.

        The same rulebook as the user's extension path: league-minimum
        salary, 20%-of-cap max, 7-year re-sign max (new CBA), and the cap
        check where the extension REPLACES the player's existing hit
        rather than stacking on top of it. The player decides through
        the same contract_appeal machinery that governs offer sheets and
        UFA talks -- loyalty, happiness, cup contention, role, and money
        all weigh in, so a disgruntled star can still walk to free
        agency. Star market-setters move the market via register_signing,
        and the human fallout (overpay verdict, fan reaction) lands on
        the AI GM exactly like the user. Returns True when the player
        signs.
        """
        p = getattr(decision, "target_player", None)
        details = getattr(decision, "offer_details", None) or {}
        if p is None:
            return False
        try:
            # Still here, still on an expiring deal?
            roster = getattr(team, "roster", None) or []
            if p not in roster:
                return False
            _contract = getattr(p, "contract", None)
            if _contract is None:
                return False
            # Same rulebook as the user and the evaluator above: the
            # extension window in transaction_windows, not a local copy.
            try:
                import transaction_windows as _twx
                _xok, _xwhy = _twx.check_window(
                    "extension", None, ctx={"player": p})
                if not _xok:
                    return False
            except Exception:
                pass
            try:
                from player_decision import wants_out as _wo
                if _wo(p):
                    return False
            except Exception:
                pass
            # Terms: clamp to the user's rulebook (7-year re-sign max,
            # league minimum, 20% of cap). The evaluation may propose 8
            # for young stars (old-CBA habit); the new CBA caps it at 7.
            try:
                from salary_cap_system import league_minimum_salary as _min_fn
                _floor = int(_min_fn(getattr(league, "season_year", None)))
            except Exception:
                _floor = 850_000
            try:
                _cap_sys = getattr(league, "salary_cap_system", None)
                _live_cap = int(_cap_sys.current_cap) if _cap_sys else 104_000_000
            except Exception:
                _live_cap = 104_000_000
            _max_sal = int(0.20 * _live_cap)
            offered = int(details.get("salary", 0) or 0)
            years = max(1, min(7, int(details.get("term", 1) or 1)))
            if offered < _floor or offered > _max_sal:
                return False
            # Cap check, mirroring the user's extension validation: the
            # new money replaces the player's existing hit.
            try:
                from salary_cap_system import (gate_charge as _gc,
                                               effective_ceiling as _ec,
                                               player_aav as _paav)
                if _gc(team) - _paav(p) + offered > _ec(team):
                    return False
            except Exception:
                return False  # fail closed: unpriceable = unaffordable
            # The handshake: the SAME appeal machinery as offer sheets /
            # UFA talks, with the stay-home bonus (current_team is team).
            # A soft yes isn't enough -- mirrors the offer-sheet bar.
            # Insult guard (same zones as the FA handshake): below 70% of
            # his ask the player walks outright -- no loyalty discount
            # covers an 8%-of-market offer.
            try:
                _ask0 = self._player_ask(p, league=league)
            except Exception:
                _ask0 = 0
            if _ask0 and offered < 0.7 * _ask0:
                try:
                    _pend = getattr(self, "_pending_news", None)
                    if not isinstance(_pend, list):
                        _pend = self._pending_news = []
                    _pend.append(
                        f"{getattr(p, 'full_name', 'A player')} turned down "
                        f"the {team.team_name}' extension offer "
                        f"(${offered:,} x {years}) -- he'll test the market.")
                except Exception:
                    pass
                return False
            try:
                from player_decision import contract_appeal as _appeal
                _score, _reasons = _appeal(
                    p, team, offered, years,
                    current_team=team, league=league)
            except Exception:
                return False
            # Deterministic bar (the offer-sheet 0.52, minus the jitter):
            # weekly processing re-proposes identical terms (the ask and
            # the boldness are both deterministic), so a jittered roll
            # would re-litigate the same rejected offer every week. A
            # rejection stands until the terms change.
            if _score < 0.52:
                try:
                    _pend = getattr(self, "_pending_news", None)
                    if not isinstance(_pend, list):
                        _pend = self._pending_news = []
                    _pend.append(
                        f"{getattr(p, 'full_name', 'A player')} turned down "
                        f"the {team.team_name}' extension offer "
                        f"(${offered:,} x {years}) -- he'll test the market.")
                except Exception:
                    pass
                return False
            # Signed. Pending extension like the user's path: current
            # hit stands until expiry (exploit lane 2026-12-25).
            try:
                from salary_cap_system import apply_extension_terms
                _mode = apply_extension_terms(_contract, offered, years)
            except Exception:
                return False  # illegal/duplicate terms: no signing
            if _mode == "immediate":
                _contract.signing_bonus = 0  # no stale bonus rides along
                # An ELC extension is a second contract, not an ELC: the
                # slide machinery must not touch it again. A pending one
                # leaves the entry-level year he is still playing alone.
                _contract.entry_level = False
                p.elc_slides_used = 0
                p.elc_seasons_completed = 0
            # Trade protection for established veterans on long deals --
            # the user can offer clauses in extensions; the AI does too.
            try:
                import trade_engine as _te
                if _mode == "immediate" and years >= 4 \
                        and _te.clause_eligible(p):
                    _te.apply_clause_to_contract(
                        _contract, "ntc", 10, player=p)
            except Exception:
                pass
            # Market feedback + human fallout, same as every signing path.
            _ask = None
            try:
                _ask = self._player_ask(p, league=league)
            except Exception:
                pass
            _set_market = False
            try:
                _cap_sys2 = getattr(league, "salary_cap_system", None)
                if _cap_sys2 is not None:
                    _p2 = getattr(p, "primary_position", "")
                    _pn2 = _p2.value if hasattr(_p2, "value") else str(_p2)
                    try:
                        from game_classes import to_100_scale as _t100c
                        _ovr100c = int(_t100c(p.overall_rating()))
                    except Exception:
                        _ovr100c = 75
                    _set_market = bool(_cap_sys2.register_signing(
                        getattr(p, "full_name", "Unknown"), offered,
                        _ovr100c, _pn2,
                        int(getattr(p, "age", 27) or 27),
                        int(getattr(league, "season_year", 0) or 0)))
            except Exception:
                pass
            try:
                from reputation_system import evaluate_contract_decision \
                    as _ecd
                _cd = _ecd(p, offered, _ask if _ask else offered,
                           team=team, league=league,
                           market_setter=bool(_set_market))
            except Exception:
                _cd = {}
            try:
                _pname = getattr(p, "full_name", "Unknown")
                try:
                    import decision_journal as _dj
                    _dj.record_signing(
                        league, team, p, offered, years,
                        source='ai_team_management._execute_contract_extension',
                        extension=True, asking=_ask or 0)
                except Exception:
                    pass
                _stories = [
                    f"The {team.team_name} have signed {_pname} to a "
                    f"{years}-year, ${offered:,}/yr extension."]
                if _set_market:
                    _stories.append(
                        f"{_pname}'s ${offered:,}/yr extension sets the "
                        f"market -- comparable stars will demand more.")
                if isinstance(_cd, dict) and _cd.get("story"):
                    _stories.append(_cd["story"])
                _pend = getattr(self, "_pending_news", None)
                if not isinstance(_pend, list):
                    _pend = self._pending_news = []
                _pend.extend(_stories)
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _execute_decisions(self, team: Team, decisions: List[AIDecision]):
        """Execute the decisions this manager owns end-to-end.

        Signings go through the league's real signing path (same ELC rules
        the user gets). Promotions are gated: unsigned prospects cannot be
        promoted, and signed prospects who are not AHL-eligible stay on the
        junior track instead of being parked in the minors.
        """
        league = getattr(self, "_league_ref", None)
        if league is None:
            return
        _fa_signed = False  # at most one signing per team per weekly tick:
        # the evaluation proposes up to 3 targets, but executing all of
        # them would drain the pool in a week. First valid handshake wins.
        for d in decisions:
            try:
                # D6: the trade decisions used to be created and silently
                # dropped here. Both now execute through the real market
                # machinery (bounded: one listing / one approach each).
                if d.decision_type == "trade_offer_veteran":
                    self._execute_veteran_trade_offer(team, d, league)
                    continue
                if d.decision_type == "trade_seek_player":
                    self._execute_acquisition_offer(team, d, league)
                    continue
                p = d.target_player
                if p is None:
                    continue
                if d.decision_type == "free_agent_offer":
                    if not _fa_signed and self._execute_free_agent_signing(
                            team, d, league):
                        _fa_signed = True
                    continue
                if d.decision_type == "contract_extension":
                    # Real executor, not a proposal: same rulebook as the
                    # user's extension path (cap, term, player handshake).
                    self._execute_contract_extension(team, d, league)
                    continue
                if d.decision_type == "release_prospect_rights":
                    # Non-tender: same landing as rights-expiry UFA in
                    # game_classes._rollover_one_prospect_rights.
                    _pros = getattr(team, "prospects", None)
                    if _pros is not None and p in _pros:
                        _pros.remove(p)
                    p.rights_team = ""
                    p.rights_expiry_year = 0
                    p.team_name = "Free Agent"
                    _fa = getattr(league, "free_agents", None)
                    if isinstance(_fa, list) and p not in _fa:
                        _fa.append(p)
                    continue
                if d.decision_type == "sign_prospect":
                    _pc = getattr(p, "contract", None)
                    if _pc is not None and int(
                            getattr(_pc, "years_remaining", 0) or 0) > 0:
                        continue  # already signed to a live deal
                    if hasattr(league, "sign_drafted_prospect"):
                        league.sign_drafted_prospect(team, p)
                elif d.decision_type == "promote_prospect":
                    prospects = getattr(team, "prospects", None)
                    ahl = getattr(team, "ahl_roster", None)
                    if prospects is None or ahl is None or p not in prospects:
                        continue
                    # Unsigned prospects have no SPC: sign first, promote later.
                    if getattr(p, "contract", None) is None:
                        continue
                    # Junior-track prospects stay in the prospects pool (their
                    # junior club), never the AHL.
                    try:
                        from game_classes import prospect_ahl_eligible
                        if not prospect_ahl_eligible(p):
                            continue
                    except Exception:
                        pass
                    prospects.remove(p)
                    if p not in ahl:
                        ahl.append(p)
            except Exception:
                continue

    def _enforce_salary_floor(self, team: Team, free_agents,
                              current_date) -> int:
        """Sign the AI club back up to the salary floor (D46, Wave B).

        The floor is a hard league rule: a club that slipped under it
        (salary dump, UFAs walking) signs its way back the same day on
        1-year deals at the player's ask. Signing mechanics mirror the
        core of _execute_free_agent_signing (contract, pool removal,
        roster add, rivalry transfer, room cascade, news line); the
        position-needs gate is relaxed because floor compliance is a
        league rule, not a hockey-fit choice -- needs-matching targets
        are still preferred. Returns the number of signings made.
        """
        try:
            from salary_cap_system import (salary_floor_for_team,
                                           total_cap_charge,
                                           league_minimum_salary)
        except Exception:
            return 0
        league = getattr(self, "_league_ref", None)
        if league is None:
            return 0
        fa_pool = getattr(league, "free_agents", None)
        if not isinstance(fa_pool, list) or not fa_pool:
            return 0
        try:
            shortfall = salary_floor_for_team(team) - int(total_cap_charge(team) or 0)
        except Exception:
            return 0
        if shortfall <= 0:
            return 0
        roster = getattr(team, "roster", None) or []

        def _demote_key(p):
            # Worst first; salary tiebreak (cheapest demotion sheds the
            # least buried AHL money -- demoting a $3.65M skater to fix a
            # $50k shortfall still leaves ~$2.4M buried charge, so the
            # signing that follows must cover far more than the original
            # gap); never demote a goalie when only 2 active (dress rule
            # is a hard invariant, worse than demoting a better skater).
            try:
                _o = float(p.overall_rating())
            except Exception:
                _o = 0.0
            try:
                _s = int(getattr(getattr(p, "contract", None),
                                 "salary", 0) or 0)
            except Exception:
                _s = 0
            _is_g = "GOALIE" in str(getattr(p, "primary_position", ""))
            _n_g = sum(1 for _q in (getattr(team, "roster", None) or [])
                       if _counts_active(_q)
                       and "GOALIE" in str(
                           getattr(_q, "primary_position", "")))
            return (1 if (_is_g and _n_g <= 2) else 0, _o, _s)
        # BPA FLOOR COMPLIANCE: If the roster is full, UPGRADE -- don't just
        # add bodies. A GM under the floor with a full roster replaces his
        # worst contracts with better players. Demoting to AHL is the
        # Eastside-style mechanism (players stay in org as depth); waiving
        # is for waiver-eligible veterans, terminating is last resort.
        # A person's club only gets here on his own click (Delegate to
        # Assistant GM): its men are moved by _floor_for_a_person instead.
        _person = is_human_managed(team)
        if _active_count(team) >= 23 and not _person:
            try:
                def _ovr(p):
                    try:
                        return float(p.overall_rating())
                    except Exception:
                        return 0.0
                # How many upgrades needed? Estimate from shortfall.
                _fa_sample = list(fa_pool)[:20] if isinstance(fa_pool, list) else []
                _avg_ask = 2000000
                if _fa_sample:
                    try:
                        _asks = [max(int(self._player_ask(p, league=league) or 0), 1000000) for p in _fa_sample]
                        if _asks:
                            _avg_ask = sum(_asks) // len(_asks)
                    except Exception:
                        pass
                _need = max(1, (shortfall + _avg_ask - 1) // max(_avg_ask, 1))
                _need = min(_need, 5)  # Cap upgrades to avoid gutting
                # Demote the worst players to AHL to make room (they stay
                # in the organization as depth -- Eastside-style).
                _sorted = sorted(
                    [p for p in roster if _counts_active(p)],
                    key=_demote_key)
                _demoted = 0
                for _p in _sorted[:_need]:
                    try:
                        import waiver_system as _ws
                        if _ws.demote_or_waive(team, _p, league=league):
                            _demoted += 1
                    except Exception:
                        continue
                roster = getattr(team, "roster", None) or []
                # Recalculate shortfall after demotions
                try:
                    shortfall = salary_floor_for_team(team) - int(total_cap_charge(team) or 0)
                except Exception:
                    pass
            except Exception:
                pass
            if _active_count(team) >= 23 and shortfall > 0:
                return 0  # Still full and still short; can't fix by adding
        try:
            import roster_limits as _rl
            if not _rl.ai_can_sign_spc(team):
                # Floor is a hard rule too: trim SPC, and if still full
                # release the worst farm contract to FA to open the slot
                # instead of sitting under the floor overnight.
                try:
                    _rl.trim_spc_to_limit(team, league=league)
                except Exception:
                    pass
            if not _rl.ai_can_sign_spc(team):
                # By mutual consent, which a player gives when his deal
                # is nearly up; the club still carries what was left of it.
                _farm = [p for p in (getattr(team, "ahl_roster", None)
                                     or [])
                         if _counts_active(p) and getattr(
                             getattr(p, "contract", None),
                             "years_remaining", 0) == 1]
                if _farm:
                    _worst = min(_farm, key=lambda p: (
                        float(p.overall_rating())
                        if hasattr(p, "overall_rating") else 0.0))
                    team.remove_player(_worst)
                    _c = getattr(_worst, "contract", None)
                    if _c is not None:
                        from salary_cap_system import (
                            minor_league_cap_charge)
                        _year = int(league.season_year)
                        _owed = dict(team.buyout_cap_hits or {})
                        _owed[_year] = (_owed.get(_year, 0)
                                        + minor_league_cap_charge(_worst))
                        team.buyout_cap_hits = _owed
                        _c.years_remaining = 0
                    _worst.team_name = "Free Agent"
                    if not _contains_identity(fa_pool, _worst):
                        fa_pool.append(_worst)
                if not _rl.ai_can_sign_spc(team):
                    return 0
        except Exception:
            pass
        strategy = self.team_strategies.get(team.team_name)
        budget = None
        needs = ()
        if strategy is not None:
            try:
                budget = int(getattr(strategy, "budget_limit", 0) or 0)
            except Exception:
                budget = None
            try:
                needs = tuple(getattr(strategy, "position_needs", None) or ())
            except Exception:
                needs = ()
        try:
            season_year = int(getattr(league, "season_year",
                                     current_date.year))
        except (TypeError, ValueError):
            season_year = current_date.year
        try:
            _min = int(league_minimum_salary(season_year) or 0)
        except Exception:
            _min = 850_000
        # The salary floor is a HARD LEAGUE RULE -- it overrides the team's
        # internal budget. A GM cannot choose to violate the floor because
        # his budget is low; he must sign to comply. (The old code returned
        # 0 here, which is why teams got stuck under the floor.)
        # Budget is still respected for the AMOUNT spent above the floor,
        # but reaching the floor itself is mandatory.

        # Asks priced once per candidate for this call: the singles
        # scan, both sorts, the signing scan and the upgrade loop
        # each re-asked the whole ~1,200-man pool (55k _player_ask
        # calls in one rollover profile). _player_ask memoizes
        # across calls; this map avoids even the key rebuild.
        _ask_cache = {}

        def _ask(p):
            _hit = _ask_cache.get(id(p))
            if _hit is not None:
                return _hit
            try:
                _v = max(int(self._player_ask(p, league=league) or 0), _min)
            except Exception:
                _v = _min
            _ask_cache[id(p)] = _v
            return _v

        _live_bids = _live_bid_ids(league)
        cands = []
        for p in list(fa_pool):
            try:
                if getattr(p, "retired", False):
                    continue
                if getattr(p, "id", None) in _live_bids:
                    continue  # open bid: floor signing must not preempt
                from draft_generator import player_locked_by_draft as _locked
                if _locked(p) or _bought_out(p, team, current_date):
                    continue
            except Exception:
                pass
            cands.append(p)
        # Best-fit cover (anti-overshoot): the old biggest-ask-first order
        # systematically overshot the floor -- e.g. $77.49M -> $82.42M on
        # ONE signing to close a $0.51M gap -- because the largest ask
        # always won. Prefer the smallest ask that covers the shortfall
        # in a single signing (needs-matching positions first). Only
        # when no affordable candidate covers it alone does the loop
        # fall back to fewest-signings (biggest asks first).
        def _need_hit(p):
            try:
                return _need_position(p) in needs
            except Exception:
                return False
        try:
            _single_ids = set()
            _singles = []
            for _p in cands:
                try:
                    if _ask(_p) >= shortfall:
                        _singles.append(_p)
                        _single_ids.add(id(_p))
                except Exception:
                    continue
            if _singles:
                _singles.sort(key=lambda p: (0 if _need_hit(p) else 1,
                                             _ask(p)))
                _rest = [p for p in cands if id(p) not in _single_ids]
                _rest.sort(key=lambda p: (0 if _need_hit(p) else 1,
                                          -_ask(p)))
                cands = _singles + _rest
            else:
                cands.sort(key=lambda p: (0 if _need_hit(p) else 1,
                                          -_ask(p)))
        except Exception:
            pass

        made = 0

        def _floor_sign(pl, sal):
            """One floor-compliance signing: contract, pool removal,
            roster add, rivalry transfer, room cascade, news line.
            Mirrors the core of _execute_free_agent_signing. Returns sal
            on success, 0 on failure (pool/roster untouched on failure --
            the caller decides what to do)."""
            try:
                _old_deal = (getattr(pl, "salary", 0),
                             getattr(pl, "contract_years", 0))
                _c0 = getattr(pl, "contract", None)
                _old_c = (getattr(_c0, "salary", 0),
                          getattr(_c0, "signing_bonus", 0),
                          getattr(_c0, "years_remaining", 0)) \
                    if _c0 is not None else None
                pl.salary = sal
                pl.contract_years = 1
                try:
                    import trade_engine as _te_clr
                    _te_clr.clear_retention_state(pl)
                except Exception:
                    pass
                _contract = getattr(pl, "contract", None)
                if _contract is not None:
                    _contract.salary = sal
                    _contract.signing_bonus = 0  # new deal: no stale bonus rides along
                    _contract.years_remaining = 1
                _remove_identity(fa_pool, pl)
                if team.add_player(pl, "roster") is False:
                    # Roster gate refused (full): put him back in the pool,
                    # without the deal he never got.
                    pl.salary, pl.contract_years = _old_deal
                    if _old_c is not None:
                        (_c0.salary, _c0.signing_bonus,
                         _c0.years_remaining) = _old_c
                    fa_pool.append(pl)
                    return 0
                try:
                    from reputation_system import on_player_transfer as _opt
                    _rivs = getattr(league, "rivalries", None)
                    if isinstance(_rivs, list):
                        _opt(_rivs, pl, from_team=None, to_team=team)
                except Exception:
                    pass
                try:
                    _dr_arr = importlib.import_module("dressing_room")
                    _dr_arr.cascade_on_arrival(team, pl, how="signing")
                except Exception:
                    pass
                try:
                    _pname = getattr(pl, "full_name", "Unknown")
                    _pend = getattr(self, "_pending_news", None)
                    if not isinstance(_pend, list):
                        _pend = self._pending_news = []
                    _pend.append(
                        f"The {team.team_name} have signed {_pname} to a "
                        f"1-year, ${sal:,} contract to reach the salary "
                        f"floor.")
                except Exception:
                    pass
                return sal
            except Exception:
                return 0

        if _person:
            return self._floor_for_a_person(team, league, cands, _ask,
                                            _floor_sign, current_date)

        def _fovr(pl):
            try:
                return float(pl.overall_rating())
            except Exception:
                return 0.0

        def _demote_worst_to_ahl():
            """Demote the worst NHL player to the AHL (stays in the org as
            depth -- Eastside-style). Returns the demoted player, or None."""
            try:
                _nhl = [pl for pl in (getattr(team, "roster", None) or [])
                        if _counts_active(pl)
                        and not getattr(pl, "is_injured", False)
                        and not bool(getattr(
                            getattr(pl, "contract", None),
                            "no_movement_clause", False))
                        and not bool(getattr(
                            pl, "no_movement_clause", False))]
                if not _nhl:
                    return None
                _nhl.sort(key=_demote_key)
                _worst = _nhl[0]
                import waiver_system as _ws
                if not _ws.demote_or_waive(team, _worst, league=league):
                    return None
                return _worst
            except Exception:
                return None

        # PERF (Muck 2026-10-03): cap the scan at the top 60 FAs by overall.
        # _player_ask() costs ~50ms per call; scanning all 1000+ FAs took
        # 60s+ per team per day. We only need 1-3 depth signings — the top
        # 60 is plenty.
        _scan = cands[:60]
        # Asks precomputed once: suffix sums tell whether the remaining
        # pool can cover the shortfall at ask at all.
        _asks = [_ask(p) for p in _scan]
        _suffix = [0] * (len(_scan) + 1)
        for _i in range(len(_scan) - 1, -1, -1):
            _suffix[_i] = _suffix[_i + 1] + _asks[_i]
        for _i, p in enumerate(_scan):
            if shortfall <= 0 or _active_count(team) >= 23:
                break
            if not _contains_identity(fa_pool, p):
                continue
            salary = _asks[_i]
            # Tiny-shortfall trap, main-loop form: the pre-pass demotion
            # sheds only part of the demoted salary (buried AHL money
            # still counts), so the recalculated shortfall can exceed
            # every remaining FA ask -- signing at ask then leaves the
            # club under the floor with an empty pool (Seattle trap).
            # When the whole remaining pool at ask cannot cover the
            # shortfall, overpay this signing to close it, bounded by
            # the same 20%-of-cap guard as the upgrade loop below.
            # Only when the scan is the whole pool: with >60 candidates
            # the unscanned tail might cover it at ask.
            if len(cands) <= 60 and _suffix[_i] < shortfall:
                _cap_max = int(getattr(team, "salary_cap", 0) or 0) \
                    or 104_000_000
                salary = max(salary,
                             min(shortfall, int(_cap_max * 0.20)))
            # Budget does NOT block floor-compliance signings: the floor is
            # a hard league rule. (The old code skipped players that would
            # exceed the internal budget, which is why teams got stuck.)
            # Budget only matters for signings ABOVE the floor, which this
            # method never does (it stops when shortfall <= 0).
            _got = _floor_sign(p, salary)
            if _got > 0:
                roster = getattr(team, "roster", None) or []
                try:
                    # Exact recalc, not shortfall -= salary: buried/dead
                    # money means a signing's cap effect is not always
                    # its face salary.
                    shortfall = (salary_floor_for_team(team)
                                 - int(total_cap_charge(team) or 0))
                except Exception:
                    shortfall -= _got
                made += 1
        # STILL SHORT WITH A FULL ROSTER: the signings above filled the 23
        # slots with cheap depth before the shortfall closed (or the
        # 5-upgrade cap in the pre-pass wasn't enough for a huge
        # shortfall). Upgrade in place -- demote the worst NHL player to
        # the AHL and sign the best available FA -- until the floor is
        # reached or no gainful move remains. Bounded so a barren FA pool
        # can't spin.
        _guard = 0
        while shortfall > 0 and _guard < 12:
            _guard += 1
            try:
                if not _rl.ai_can_sign_spc(team):
                    break  # 50-contract limit is hard, even for the floor
            except Exception:
                pass
            try:
                _nhl_now = [pl for pl in (getattr(team, "roster", None)
                                          or []) if _counts_active(pl)]
                if not _nhl_now:
                    break
                _nhl_now.sort(key=_demote_key)
                _worst_now = _nhl_now[0]
                _worst_sal = 0
                try:
                    _wc = getattr(_worst_now, "contract", None)
                    _worst_sal = int(getattr(_wc, "salary", 0) or 0)
                except Exception:
                    pass
                # Best available FA: needs-matching first, then biggest ask.
                _pool = []
                for _pl in (list(fa_pool) if isinstance(fa_pool, list)
                            else []):
                    try:
                        if getattr(_pl, "retired", False):
                            continue
                        if getattr(_pl, "id", None) in _live_bids:
                            continue
                        from draft_generator import player_locked_by_draft \
                            as _locked2
                        if _locked2(_pl) or _bought_out(_pl, team, current_date):
                            continue
                    except Exception:
                        pass
                    _pool.append(_pl)
                if not _pool:
                    break
                try:
                    _needs_now = needs
                except Exception:
                    _needs_now = ()
                def _bhit(_pl):
                    try:
                        return (getattr(_pl, "primary_position", None)
                                in _needs_now)
                    except Exception:
                        return False
                _pool.sort(key=lambda _pl: (0 if _bhit(_pl) else 1,
                                            -_ask(_pl)))
                _best = _pool[0]
                _best_ask = _ask(_best)
                # Tiny-shortfall trap: full roster, worst salary >=
                # every FA ask, shortfall $74k -- the old gainful guard
                # broke and the club sat under the floor for days.
                # Real clubs overpay to hit the floor: pay ask, or
                # worst+shortfall when that is what compliance costs
                # (bounded by the cap: floor < cap by construction).
                _pay = max(_best_ask, _worst_sal + shortfall)
                _cap_max = int(getattr(team, "salary_cap", 0) or 0) \
                    or 104_000_000
                if _pay > int(_cap_max * 0.20):
                    break
                _demoted = _demote_worst_to_ahl()
                if _demoted is None:
                    break
                _got2 = _floor_sign(_best, _pay)
                if _got2 <= 0:
                    # Signing failed after the demotion: try to restore.
                    try:
                        _demoted.on_waivers = False
                        _demoted.waiver_days = 0
                        _wire = getattr(league, "waiver_list", None)
                        if isinstance(_wire, list) and _demoted in _wire:
                            _wire.remove(_demoted)
                        team.add_player(_demoted, "roster")
                    except Exception:
                        pass
                    break
                made += 1
                roster = getattr(team, "roster", None) or []
                try:
                    shortfall = (salary_floor_for_team(team)
                                 - int(total_cap_charge(team) or 0))
                except Exception:
                    shortfall -= _got2
            except Exception:
                break
        return made

    def _floor_for_a_person(self, team, league, free_agents, ask, sign,
                            today) -> int:
        """Reach the floor for a GM who told his assistant to: the cheapest
        man who closes the gap, never a star nobody asked for. A full
        roster first stashes its injured, then sends down a man nobody
        would claim; without either, nothing is signed."""
        import roster_limits as rl
        import waiver_system
        from auto_resolve import auto_fix_roster_limit
        from salary_cap_system import (salary_floor_for_team,
                                       total_cap_charge)
        left, made = list(free_agents), 0

        def short():
            return salary_floor_for_team(team) - int(
                total_cap_charge(team) or 0)

        while short() > 0 and left and made < 8 and rl.ai_can_sign_spc(team):
            full = not rl.camp_rosters_open(today) \
                and rl.active_roster_count(team) >= rl.active_max(team)
            if full and not rl.apply_ir_quick_fix(team, today)[0]:
                spare, _why = auto_fix_roster_limit(team, 1)
                if not spare or not waiver_system.demote_or_waive(
                        team, spare[0], league=league, ordered=True):
                    break
            gap = short()       # the man sent down took salary with him
            enough = [p for p in left if ask(p) >= gap]
            man = min(enough, key=ask) if enough else max(left, key=ask)
            left.remove(man)
            if sign(man, ask(man)) > 0:
                made += 1
        return made

    def _trim_roster_to_best_23(self, team: Team, current_date) -> int:
        """A GM keeps his 23 BEST players on the NHL roster.

        If the NHL roster exceeds 23, DEMOTE the worst players to the AHL
        (not waive -- they stay in the organization as depth). This is
        Eastside-style roster management: the AHL is your depth pool,
        promotion/demotion is the normal mechanism. Waiving is for
        waiver-eligible veterans; terminating contracts is last resort.
        Returns the number of players demoted.
        """
        if is_human_managed(team):  # PD-12/13: human clubs exempt
            return 0
        try:
            roster = getattr(team, "roster", None) or []
            # 23-man rule counts ACTIVE players only: a raw 26-man list
            # with 4 on IR is legal, and demoting the raw-worst bodies
            # shipped fillers/IR players to the farm (ahl bloat root).
            _active = _active_count(team)
            if _active <= 23:
                return 0
            def _ovr(p):
                try:
                    return float(p.overall_rating())
                except Exception:
                    return 0.0
            _sorted = sorted(
                [p for p in roster if _counts_active(p)], key=_ovr)
            _to_cut = _active - 23
            demoted = 0
            from roster_limits import can_spare
            for _p in _sorted:
                if demoted >= _to_cut:
                    break
                if not can_spare(team, _p):
                    continue  # he is the sixth defenceman
                try:
                    # Waiver-eligible veterans go on the wire;
                    # exempt players assign straight to the AHL.
                    import waiver_system as _ws
                    if _ws.demote_or_waive(
                            team, _p,
                            league=getattr(self, "_league_ref", None)):
                        demoted += 1
                except Exception:
                    continue
            return demoted
        except Exception:
            return 0

    def _upgrade_roster_bpa(self, team: Team, free_agents,
                            current_date) -> int:
        """BPA UPGRADE: constantly make the roster the best it can be.

        A real GM doesn't just fill holes -- he upgrades. If a free agent
        is clearly better than the worst roster player at that position,
        sign the FA and waive the worst player. This keeps the roster
        constantly improving, not just treading water.

        Returns the number of upgrades made.
        """
        try:
            from salary_cap_system import total_cap_charge
        except Exception:
            return 0
        from exploit_rulings_pd21 import market_first_blocks as _market_first
        league = getattr(self, "_league_ref", None)
        if league is None:
            return 0
        fa_pool = getattr(league, "free_agents", None)
        if not isinstance(fa_pool, list) or not fa_pool:
            return 0
        roster = getattr(team, "roster", None) or []
        if len(roster) < 18:  # Too thin to be cutting; fill first
            return 0
        # SPC-full no longer bails the whole pass (pool lane): a clear
        # upgrade releases the worst farm contract via make_spc_room.
        try:
            import roster_limits as _rl
        except Exception:
            _rl = None

        def _ovr(p):
            try:
                return float(p.overall_rating())
            except Exception:
                return 0.0

        _perc_cache = {}

        def _perceived(p):
            # External talent read through scout belief (fog parity).
            # Beta9: within-call memo -- the FA pool is sorted by this
            # then the top 10 are re-read. Inputs (true overall,
            # own-ness, scout eye, report viewings) cannot change for
            # a still-external FA during this call: signings only make
            # the signed FA own, and he is not re-queried.
            _hit = _perc_cache.get(id(p))
            if _hit is not None:
                return _hit
            try:
                _v = float(_rl.perceived_overall(p, team)) \
                    if _rl is not None else _ovr(p)
            except Exception:
                _v = _ovr(p)
            _perc_cache[id(p)] = _v
            return _v

        def _ask(p):
            try:
                return max(int(self._player_ask(p, league=league) or 0), 850000)
            except Exception:
                return 850000

        # Group roster by position, find worst in each group
        from collections import defaultdict
        _by_pos = defaultdict(list)
        for p in roster:
            if not _counts_active(p):
                continue  # never BPA-demote a filler/IR body to farm
            try:
                pos = getattr(p, "primary_position", None)
                _by_pos[pos].append(p)
            except Exception:
                continue

        made = 0
        # Check each FA: is he better than our worst at his position?
        # Sort FAs by overall (best first) to prioritize impact upgrades.
        _live_bids = _live_bid_ids(league)
        _fa_sorted = []
        for fa in list(fa_pool):
            try:
                if getattr(fa, "retired", False):
                    continue
                if getattr(fa, "id", None) in _live_bids:
                    continue  # open bid: BPA upgrade must not preempt
                if _market_first(_perceived(fa), current_date, player=fa):
                    continue  # still taking bids
                from draft_generator import player_locked_by_draft as _locked
                if _locked(fa) or _bought_out(fa, team, current_date):
                    continue
                _fa_sorted.append(fa)
            except Exception:
                continue
        _fa_sorted.sort(key=_perceived, reverse=True)

        for fa in _fa_sorted[:10]:  # Check top 10 FAs only (performance)
            try:
                fa_pos = getattr(fa, "primary_position", None)
                fa_ovr = _perceived(fa)
                # Find worst roster player at this position
                _candidates = [
                    q for q in _by_pos.get(fa_pos, [])
                    if not getattr(q, "is_injured", False)
                    and not bool(getattr(
                        getattr(q, "contract", None),
                        "no_movement_clause", False))
                    and not bool(getattr(q, "no_movement_clause", False))]
                if not _candidates:
                    continue
                _worst = min(_candidates, key=_ovr)
                _worst_ovr = _ovr(_worst)
                # BPA threshold: FA must be meaningfully better (+3 overall)
                # A GM doesn't churn for marginal gains.
                if fa_ovr < _worst_ovr + 3.0:
                    continue
                # Cap check: the demoted worst still counts his buried
                # charge, so relief is AAV - buried (one-way: only the
                # $1.225M exemption), not his full salary. The old
                # FA-minus-worst-salary delta overshot by up to
                # worst_salary - $1.225M per upgrade.
                try:
                    fa_salary = _ask(fa)
                    if _market_first(fa_ovr, current_date, fa_salary, fa):
                        continue
                    from salary_cap_system import (
                        cap_headroom as _hr, player_aav as _aav,
                        minor_league_cap_charge as _buried)
                    _relief = _aav(_worst) - _buried(_worst)
                    if fa_salary - _relief > _hr(team):
                        continue
                except Exception:
                    continue
                if _rl is not None and not _rl.make_spc_room(
                        team, league, incoming_ovr=fa_ovr):
                    continue
                # Make the upgrade: demote worst to AHL (stays in org as
                # depth), sign FA to NHL. This is Eastside-style: the AHL
                # is your depth pool. Waiving is for waiver-eligible vets;
                # terminating is last resort. Demotion keeps the player
                # available for injuries, slumps, and matchups.
                try:
                    import waiver_system as _ws
                    if not _ws.demote_or_waive(team, _worst, league=league):
                        continue
                    # Sign the FA
                    fa.salary = fa_salary
                    fa.contract_years = 1
                    _contract = getattr(fa, "contract", None)
                    if _contract is not None:
                        _contract.salary = fa_salary
                        _contract.signing_bonus = 0  # new deal: no stale bonus rides along
                        _contract.years_remaining = 1
                    _remove_identity(fa_pool, fa)
                    team.add_player(fa, "roster")
                    # Update position group
                    _by_pos[fa_pos].remove(_worst)
                    _by_pos[fa_pos].append(fa)
                    made += 1
                    try:
                        _pname = getattr(fa, "full_name", "Unknown")
                        _wname = getattr(_worst, "full_name", "Unknown")
                        _pend = getattr(self, "_pending_news", None)
                        if not isinstance(_pend, list):
                            _pend = self._pending_news = []
                        _pend.append(
                            f"The {team.team_name} upgraded: signed {_pname} "
                            f"({fa_ovr:.0f} ovr) and waived {_wname} "
                            f"({_worst_ovr:.0f} ovr).")
                    except Exception:
                        pass
                except Exception:
                    continue
                if made >= 3:  # Limit to 3 upgrades per cycle (don't churn)
                    break
            except Exception:
                continue
        return made

    def _ensure_roster_depth(self, team: Team, free_agents,
                             current_date) -> int:
        """Fill out the roster to have options (not a skeleton crew).

        A GM maintains roster depth for injuries, slumps, and matchups.
        If the NHL roster is under 21 players, sign the best available
        free agents to 1-year deals. This is separate from floor compliance
        -- it's about having options, not just meeting the minimum.
        Returns the number of signings made.
        """
        try:
            from salary_cap_system import total_cap_charge
        except Exception:
            return 0
        from exploit_rulings_pd21 import market_first_blocks as _market_first
        league = getattr(self, "_league_ref", None)
        if league is None:
            return 0
        fa_pool = getattr(league, "free_agents", None)
        if not isinstance(fa_pool, list):
            fa_pool = []
        roster = getattr(team, "roster", None) or []
        _live_bids = _live_bid_ids(league)
        # Target 22 (leave one spot for flexibility); don't exceed 23.
        target = 22
        if _active_count(team) >= target:
            return 0
        try:
            import roster_limits as _rl
        except Exception:
            _rl = None
        # Beta9: within-call perceived memo. The pool is scanned for
        # its best, then sorted by the same read, then top candidates
        # are re-read for make_spc_room. For a still-external FA the
        # belief inputs cannot change during this call (recalls/signings
        # only change own-ness of the moved player, who is not
        # re-queried as an FA), so the memo is exact.
        _perc_cache = {}

        def _perc(p):
            _hit = _perc_cache.get(id(p))
            if _hit is not None:
                return _hit
            _v = float(_rl.perceived_overall(p, team))
            _perc_cache[id(p)] = _v
            return _v

        # Own farm first (pool lane): depth signings previously jumped
        # straight to the FA pool while better AHL players sat buried.
        made_recalls = 0
        if _rl is not None:
            try:
                # Recall only while the farm's best beats the FA pool's
                # best perceived skater -- best available, either source.
                _fa_best = 0.0
                for _p in list(fa_pool):
                    try:
                        if getattr(_p, "retired", False) \
                                or getattr(_p, "is_injured", False) \
                                or getattr(_p, "id", None) in _live_bids:
                            continue
                        if _market_first(_perc(_p), current_date, player=_p):
                            continue
                        _fa_best = max(_fa_best, _perc(_p))
                    except Exception:
                        continue
                while _active_count(team) < target:
                    _farm = [p for p in _rl.recall_candidates(team, 1, 0)
                             if not _rl._is_goalie(p)]
                    if not _farm or _rl._overall(_farm[0]) < _fa_best:
                        break
                    got = _rl.recall_best_available(team, need_skaters=1)
                    if not got:
                        break
                    made_recalls += len(got)
            except Exception:
                pass
            if _active_count(team) >= target:
                return made_recalls
        # Check cap space (can't exceed the cap). Use a conservative
        # estimate: if we can't determine the ceiling, skip the check
        # (the signing itself will fail gracefully if illegal).
        try:
            from salary_cap_system import total_cap_charge
            current = int(total_cap_charge(team) or 0)
            # Real team cap (re-soak: hardcoded $90M vs a $104-120M cap
            # blocked depth signings and left rosters at 19).
            cap_max = int(getattr(team, "salary_cap", 0) or 0) \
                or 104_000_000
        except Exception:
            return 0
        # Sort FAs by overall (best available first for depth).
        cands = []
        for p in list(fa_pool):
            try:
                if getattr(p, "retired", False):
                    continue
                if getattr(p, "id", None) in _live_bids:
                    continue  # open bid: depth signing must not preempt
                if _rl is not None and _market_first(_perc(p), current_date,
                                                     player=p):
                    continue  # still taking bids
                from draft_generator import player_locked_by_draft as _locked
                if _locked(p) or _bought_out(p, team, current_date):
                    continue
                cands.append(p)
            except Exception:
                pass
        try:
            if _rl is not None:
                cands.sort(key=_perc, reverse=True)
            else:
                cands.sort(key=lambda p: p.overall_rating(), reverse=True)
        except Exception:
            pass
        made = 0
        # PERF (Muck 2026-10-03): cap the scan at the top 60 FAs by overall.
        # _player_ask() costs ~50ms per call; scanning all 1000+ FAs took
        # 60s+ per team per day. We only need 1-3 depth signings — the top
        # 60 is plenty.
        for p in cands[:60]:
            roster = getattr(team, "roster", None) or []
            if _active_count(team) >= target:
                break
            if not _contains_identity(fa_pool, p):
                continue
            try:
                salary = max(int(self._player_ask(p, league=league) or 0),
                             850_000)
            except Exception:
                salary = 850_000
            if _market_first(0, current_date, salary, p):
                continue
            # Don't exceed the cap (gate headroom: buried/dead spent,
            # LTIR relief honored).
            try:
                from salary_cap_system import cap_headroom as _hr2
                if salary > _hr2(team):
                    continue
            except Exception:
                continue  # fail closed: unpriceable = unaffordable
            if _rl is not None and not _rl.make_spc_room(
                    team, league, incoming_ovr=_perc(p)):
                continue
            try:
                p.salary = salary
                p.contract_years = 1
                _contract = getattr(p, "contract", None)
                if _contract is not None:
                    _contract.salary = salary
                    _contract.signing_bonus = 0  # new deal: no stale bonus rides along
                    _contract.years_remaining = 1
                _remove_identity(fa_pool, p)
                team.add_player(p, "roster")
                made += 1
            except Exception:
                continue
        return made + made_recalls

    def _ensure_farm_depth(self, team: Team, free_agents,
                           current_date) -> int:
        """Refill a drained farm to a dressable slate (PD-08, lane6).

        Generation deals every org a 20-man farm (12F/6D/2G), but
        nothing maintained it: expiries, retirements and call-ups
        only drained it (observed farms of 5-13), and
        _ensure_roster_depth above only fills the NHL roster --
        recalling from the farm makes the hole deeper. When a
        position group is below the dressable slate, sign FA
        depth on two-way minor-league
        deals (fully buried, no cap charge) at the missing
        positions. Bounded: max 2 signings per club per day,
        depth money only (ask <= $1.25M), perceived talent only
        (fog parity), SPC limit honoured via make_spc_room.
        Human clubs never reach here (process_daily_decisions
        skips them). Returns signings made.
        """
        def _group(p):
            pos = str(getattr(getattr(p, "primary_position", None),
                              "value", "") or "").upper()
            if pos == "G":
                return "G"
            if pos in ("LD", "RD", "D"):
                return "D"
            return "F"

        farm = [p for p in (getattr(team, "ahl_roster", None) or [])
                if _counts_active(p)]
        counts = {"F": 0, "D": 0, "G": 0}
        for p in farm:
            counts[_group(p)] += 1
        slate = {"F": 12, "D": 6, "G": 2}
        needs = {g: slate[g] - counts[g] for g in slate
                 if counts[g] < slate[g]}
        if not needs:
            return 0
        league = getattr(self, "_league_ref", None)
        if league is None:
            return 0
        fa_pool = getattr(league, "free_agents", None)
        if not isinstance(fa_pool, list) or not fa_pool:
            return 0
        try:
            import roster_limits as _rl
        except Exception:
            return 0
        _live_bids = _live_bid_ids(league)
        cands = []
        for p in list(fa_pool):
            try:
                if (getattr(p, "retired", False)
                        or getattr(p, "is_injured", False)
                        or getattr(p, "id", None) in _live_bids
                        or int(getattr(p, "age", 99) or 99) > 33
                        or _group(p) not in needs):
                    continue
                from draft_generator import \
                    player_locked_by_draft as _locked
                if _locked(p) or _bought_out(p, team, current_date):
                    continue
                perc = float(_rl.perceived_overall(p, team))
                if perc > 74:  # NHL talent is not farm depth money
                    continue
                cands.append((perc, p))
            except Exception:
                continue
        cands.sort(key=lambda cp: cp[0], reverse=True)
        made = 0
        # Scarcest group first (goalies, then defence, then forwards).
        for group in ("G", "D", "F"):
            while needs.get(group, 0) > 0 and made < 2:
                pick = None
                for perc, p in cands:
                    if _group(p) != group:
                        continue
                    if not _contains_identity(fa_pool, p):
                        continue
                    try:
                        ask = int(self._player_ask(
                            p, league=league) or 0)
                    except Exception:
                        ask = 850_000
                    if ask > 1_250_000:
                        continue  # depth money only
                    pick = (perc, p, ask)
                    break
                if pick is None:
                    break
                perc, p, ask = pick
                if not _rl.make_spc_room(team, league,
                                         incoming_ovr=perc):
                    return made
                salary = min(max(ask, 850_000), 1_250_000)
                try:
                    _remove_identity(fa_pool, p)
                    _contract = getattr(p, "contract", None)
                    if _contract is not None:
                        _contract.salary = salary
                        _contract.signing_bonus = 0
                        _contract.years_remaining = 1
                        _contract.two_way = True
                        _contract.ahl_salary = int(salary * 0.4)
                    p.salary = salary
                    p.contract_years = 1
                    team.add_player(p, "ahl")
                except Exception:
                    break
                needs[group] -= 1
                made += 1
            if made >= 2:
                break
        return made

    def _execute_veteran_trade_offer(self, team: Team, decision: AIDecision,
                                     league) -> None:
        """Shop a veteran through the real trade market (D6).

        Creates a market listing via trade_market.list_piece -- bidding
        rounds, bidder matching, and execution then run through the
        existing path. Bounded by the market's own guards: one listing per
        player, relist cooldown, per-team and league caps, deal cooldown.
        Never raises.
        """
        try:
            import trade_market as tm
            veteran = getattr(decision, "target_player", None)
            if veteran is None or league is None:
                return
            vid = getattr(veteran, "id", None)
            try:
                if all(getattr(p, "id", None) != vid
                       for p in (getattr(team, "roster", None) or [])):
                    return  # no longer ours to shop
            except Exception:
                return
            today = getattr(decision, "timestamp", None)
            # Panic/urgency discount from _sell_pressure: a pressured,
            # low-skill GM lists at a discount; a skilled GM holds for
            # value. Additive: absent key = full ask, as before.
            _params = None
            try:
                _details = getattr(decision, "offer_details", None) or {}
                _disc = float(_details.get("ask_discount", 0.0) or 0.0)
                if _disc > 0.0:
                    _params = {"ask_discount": min(0.5, _disc)}
            except Exception:
                _params = None
            tm.list_piece(None, league, team, veteran,
                          source="ai_decision", today=today, params=_params)
        except Exception:
            pass

    def _execute_acquisition_offer(self, team: Team, decision: AIDecision,
                                   league) -> None:
        """Seek a player fitting a need (D6)."""
        try:
            import trade_market as tm
            import trade_engine as te
            if league is None:
                return
            details = getattr(decision, "offer_details", None) or {}
            need_pos = details.get("position_needed") or ""
            need_pos = str(getattr(need_pos, "value", need_pos)).upper()
            try:
                max_salary = float(details.get("max_salary") or 0)
            except Exception:
                max_salary = 0
            if not need_pos or max_salary <= 0:
                return
            tname = getattr(team, "team_name", "") or ""
            market = tm.get_market(league)
            today = getattr(decision, "timestamp", None) or date.today()
            try:
                _cd = market.get("deal_cooldown", {}) or {}

                def _cool(nm):
                    try:
                        until = _cd.get(nm, "")
                        return bool(until) and str(until) >= today.isoformat()
                    except Exception:
                        return False

                if _cool(tname):
                    return  # deal cooldown gates initiating
            except Exception:
                pass

            def _pos_of(p):
                return str(getattr(
                    getattr(p, "primary_position", ""), "value",
                    getattr(p, "primary_position", ""))).upper()

            def _in_group(code):
                if need_pos == "D":
                    return code in ("LD", "RD", "D")
                return code == need_pos

            # Weakest roster spot at the needed position: the target of
            # the upgrade. No mates at the position -> nothing to seek.
            # Tier-based (Muck 2026-10-01): weakest TIER, as the AI reads
            # its own roster (true tiers -- same gauge as the human).
            try:
                from attribute_composites import talent_tier as _tt_w
                from attribute_composites import tier_index as _tix_w
                mates = [p for p in (getattr(team, "roster", None) or [])
                         if _in_group(_pos_of(p))]
                if not mates:
                    return
                weakest = min(
                    mates,
                    key=lambda p: _tix_w(_tt_w(p.overall_rating()))
                    if hasattr(p, "overall_rating") else 99)
                weak_tidx = _tix_w(_tt_w(weakest.overall_rating()))
            except Exception:
                return
            # Candidate pool: other AI clubs' trade blocks. Players already
            # on open market listings are handled by the market's own bidder
            # matching -- no double approach. Tier-based (Muck 2026-10-01):
            # an upgrade is a strictly better TIER as this club perceives
            # the candidate (fogged -- same fog the human gets on other
            # clubs' players).
            try:
                idx = tm._player_index(league)
                listed_ids = {li.get("player_id")
                              for li in tm._active_listings(market)}
                blocks = tm.get_trade_blocks(league) or {}
            except Exception:
                return
            try:
                from attribute_composites import ai_perceived_tier as _apt_b
                from attribute_composites import tier_index as _tix_b
            except Exception:
                _apt_b, _tix_b = None, None
            best, best_owner, best_tidx = None, None, weak_tidx
            for oname, pids in blocks.items():
                if not oname or oname == tname:
                    continue
                try:
                    owner = next(
                        (t for t in (getattr(league, "teams", None) or [])
                         if getattr(t, "team_name", "") == oname), None)
                    if owner is None or is_human_managed(owner):
                        continue  # never poach the human club this way
                    if _cool(oname):
                        continue
                except Exception:
                    continue
                for pid in (pids or []):
                    try:
                        if pid in listed_ids:
                            continue
                        cand, cand_owner = idx.get(pid, (None, None))
                        if cand is None or cand_owner is None:
                            continue
                        if getattr(cand_owner, "team_name", "") != oname:
                            continue  # stale block: not theirs to move
                        if not _in_group(_pos_of(cand)):
                            continue
                        try:
                            sal = float(getattr(getattr(
                                cand, "contract", None), "salary", 0) or 0)
                        except Exception:
                            sal = 0
                        if sal > max_salary:
                            continue
                        try:
                            _cand_tidx = _tix_b(_apt_b(cand, team)) \
                                if _apt_b else 99
                        except Exception:
                            _cand_tidx = 99
                        if _cand_tidx < best_tidx:
                            best, best_owner, best_tidx = cand, owner, _cand_tidx
                    except Exception:
                        continue
            if best is None or best_owner is None:
                return
            # Size the offer through the market's own bid builder, then let
            # the target GM answer through the real evaluation (greed, needs,
            # situational context -- the existing AI logic, untouched).
            try:
                ask = float(te.player_trade_value(best, perceiver_team=team))
            except Exception:
                return
            assets = tm.build_bid(None, league, team, best, best_owner, ask)
            if not assets:
                return
            try:
                sit = None
                try:
                    import trade_storylines as tsl
                    sit = tsl.situational_context(None, team, best_owner)
                except Exception:
                    sit = None
                try:
                    resp = te.ai_consider_trade(
                        best_owner, list(assets), [best], user_team=team,
                        patience=1.0, situational=sit)
                except TypeError:
                    resp = te.ai_consider_trade(
                        best_owner, list(assets), [best], user_team=team,
                        patience=1.0)
            except Exception:
                return
            if getattr(resp, "decision", "reject") == "accept":
                # The caller looks at the bill too: a hole in the lineup is
                # worth a little extra, not a fleecing.
                _bill = sum(float(te.asset_value(a, perceiver_team=team))
                            for a in assets)
                if _bill > 1.25 * ask:
                    resp = None
            if getattr(resp, "decision", "reject") != "accept":
                # Deal died: spend no waivers.
                try:
                    tm._clear_waiver(best)
                    tm._clear_waivers(assets)
                except Exception:
                    pass
                return
            # Consent before the gate: each clause gets its one conversation;
            # a refusal is a clean no-deal, never a silent preflight death.
            try:
                ok, _n, _r = tm.resolve_clause_consent(
                    None, league, best_owner, team, [best])
                if ok:
                    ok, _n2, _r2 = tm.resolve_clause_consent(
                        None, league, team, best_owner, list(assets))
                if not ok:
                    try:
                        tm._clear_waiver(best)
                        tm._clear_waivers(assets)
                    except Exception:
                        pass
                    return
            except Exception:
                pass
            try:
                trade = te.execute_trade(
                    best_owner, team, [best], list(assets),
                    date_str=today.isoformat(), league=league)
            except Exception:
                trade = None
            if trade is None or \
                    getattr(trade, "summary", "").startswith("BLOCKED:"):
                # Gate refused (cap/freeze/clause): nothing moved, spend no
                # waivers.
                try:
                    tm._clear_waiver(best)
                    tm._clear_waivers(assets)
                except Exception:
                    pass
        except Exception:
            pass

    def _build_extension_plan(self, team: Team, identity, strategy,
                              current_date: date):
        """One club's forward book for this pass (ai_extension_planning).

        Who the GM considers franchise pieces (stars AND the young future
        core), what their next deals project to, and how much of today's
        money is already spoken for.
        """
        import ai_extension_planning as _aep
        try:
            from salary_cap_system import total_cap_charge as _tcc
        except Exception:
            _tcc = None
        try:
            from salary_cap_system import league_minimum_salary as _lms
            _lmin = int(_lms())
        except Exception:
            _lmin = 775_000
        _cap_sys = getattr(self, "_cap_system", None)
        _ceiling = int(_cap_sys.current_cap) if _cap_sys is not None \
            else 104_000_000
        try:
            _charge = int(_tcc(team)) if _tcc is not None else 0
        except Exception:
            _charge = 0
        if _charge <= 0:
            _charge = sum(int(getattr(getattr(p, "contract", None),
                                      "salary", 0) or 0)
                          for p in (getattr(team, "roster", None) or []))
        _lg = getattr(self, "_league_ref", None)
        _ask = lambda p: self._player_ask(p, league=_lg)
        return _aep.plan(team, identity=identity, strategy=strategy,
                         ask_fn=_ask, cap_ceiling=_ceiling,
                         current_charge=_charge, current_date=current_date,
                         league_min=_lmin)

    def _evaluate_contract_extensions(self, team: Team, strategy: TeamStrategy,
                                    current_date: date) -> List[AIDecision]:
        """Evaluate contract extension opportunities.

        Candidates are players whose contracts genuinely expire after this
        season (years_remaining == 1) -- not a random sample. Players who
        want out skip extensions entirely; they use the holdout path.
        """
        decisions = []

        # Find players with expiring contracts
        try:
            from player_decision import wants_out as _wants_out
        except Exception:
            _wants_out = None
        # Eligibility is the SHARED rulebook -- the exact function gating
        # the user's extension path (transaction_windows.check_window).
        # Final year of the deal, including the June exclusive re-sign
        # window after age_one_year decrements years_remaining to 0.
        # No parity gap in either direction: the AI gets exactly the
        # window the user gets.
        try:
            import transaction_windows as _tw
            _tw_ok = lambda p: _tw.check_window(
                "extension", current_date, ctx={"player": p})[0]
        except Exception:
            _tw_ok = lambda p: True
        expiring_players = []
        for player in team.roster:
            try:
                _c = getattr(player, 'contract', None)
                if _c is None:
                    continue
                if getattr(_c, "pending_extension_years", 0):
                    continue  # signed already; it starts next season
                if not _tw_ok(player):
                    continue
                if _wants_out is not None and _wants_out(player):
                    continue
                expiring_players.append(player)
            except Exception:
                continue
        
        # The forward book orders the table: franchise pieces negotiate
        # first, and non-pieces spend only from the discretionary remainder.
        # When the plan says next summer's $15M man owns the money, the
        # questionable piece waits.
        _plan0 = self._ext_plans.get(team.team_name)
        _plan_remaining = int(_plan0.discretionary) if _plan0 is not None \
            else 10 ** 12
        # Every deal signed today starts on the same July 1.
        _room_next = int(_plan0.room_next) if _plan0 is not None \
            else 10 ** 12
        if _plan0 is not None:
            _order = {id(q["player"]): i for i, q in enumerate(_plan0.queue)}
            expiring_players.sort(key=lambda p: _order.get(id(p), 10 ** 6))

        for player in expiring_players:
            # Decide whether to extend based on strategy. A player coming
            # off his ELC is always an extension candidate -- he's your
            # own drafted kid, not a roster-shape decision; the strategy
            # question is the terms, not whether to make an offer.
            # (Non-tendering him means losing the asset for nothing.)
            try:
                _on_elc = bool(getattr(
                    getattr(player, "contract", None), "entry_level",
                    False))
            except Exception:
                _on_elc = False
            should_extend = (_on_elc
                             or self._should_extend_player(player, strategy, team=team))
            
            if should_extend:
                # Young stars get top extension priority: sign them a year
                # early at today's market rather than risking next year's
                # ask after another cap jump (the Carlsson lesson).
                try:
                    from game_classes import to_100_scale
                    _ovr100 = int(to_100_scale(player.overall_rating()))
                except Exception:
                    _ovr100 = 75
                # Tier-based (Muck 2026-10-01): a "young star" is Elite+
                # (88+), the tier the human reads -- not a 1-point cutoff.
                try:
                    from attribute_composites import talent_tier as _tt_ys
                    from attribute_composites import tier_index as _tix_ys
                    _is_star = _tix_ys(_tt_ys(player.overall_rating())) <= 1
                except Exception:
                    _is_star = _ovr100 >= 84  # RE-ANCHOR Elite floor
                _young_star = player.age <= 24 and _is_star
                # A GM on the hot seat pushes extensions through faster --
                # losing a star for nothing is a firing offense -- but only
                # as far as his personality bends. A builder who trusts his
                # vision doesn't panic; a warned GM can't get big money
                # approved anyway.
                _sec = self.gm_security.get(team.team_name)
                _urgency = 0.95 if _young_star else 0.8
                if _sec is not None and _sec.hot_seat and not _sec.owner_warning:
                    _ident2 = self.gm_identities.get(team.team_name)
                    _pr2 = _ident2.pressure_response if _ident2 is not None else 0.5
                    _urgency = min(1.0, _urgency + 0.1 * _pr2)
                # The offer anchors to the player's ASK (the same number
                # the user negotiates against), scaled by this GM's
                # boldness -- exactly like the FA path. Anchoring to the
                # internal estimate instead would systematically lowball:
                # the handshake zones are measured against the ask.
                try:
                    _ask_e = self._player_ask(player, league=getattr(
                        self, "_league_ref", None))
                except Exception:
                    _ask_e = self._estimate_player_salary(player)
                try:
                    from salary_cap_system import total_cap_charge as _tcc_e
                    _cap_sys_e = getattr(self, "_cap_system", None)
                    _cap_e = int(_cap_sys_e.current_cap) \
                        if _cap_sys_e else 104_000_000
                    _room_e = _cap_e - (int(_tcc_e(team)) - int(
                        getattr(getattr(player, "contract", None),
                                "salary", 0) or 0))
                except Exception:
                    _room_e = 0
                try:
                    _bold_e = self._offer_boldness(
                        team, strategy, player, player.overall_rating(),
                        _ask_e, max(0, _room_e))
                except Exception:
                    _bold_e = 0.95
                # Analytics read, same as the UFA path: process over
                # results for progressive rooms, scoresheet for
                # old-school ones. The ask stays the anchor.
                _offer_e = int(_ask_e * _bold_e
                               * self._analytics_offer_multiplier(player,
                                                                  team))
                if _offer_e > max(0, _room_e):
                    # Can't afford the ask: skip rather than insult him.
                    continue
                _is_piece_e = False
                if _plan0 is not None:
                    _is_piece_e = any(q["player"] is player and q["is_piece"]
                                      for q in _plan0.queue)
                if not _is_piece_e and _offer_e > max(0, _plan_remaining):
                    # The forward book has this money earmarked for the
                    # core's upcoming raises -- not for depth today.
                    continue
                # Even a star has to fit next year, next to everyone else
                # who is already signed for it. The best come first.
                if int(getattr(player.contract, "years_remaining", 0)
                       or 0) == 1:
                    if _offer_e > max(0, _room_next):
                        continue
                    _room_next -= _offer_e
                if not _is_piece_e:
                    _plan_remaining -= _offer_e
                decision = AIDecision(
                    team_name=team.team_name,
                    decision_type="contract_extension",
                    target_player=player,
                    offer_details={
                        "salary": _offer_e,
                        "term": self._determine_contract_length(player, strategy, perceiver_team=team)
                    },
                    priority_score=_urgency,
                    reasoning=("Lock up young star early before the "
                                "market moves" if _young_star
                                else "Key player fitting strategy"),
                    timestamp=current_date
                )
                decisions.append(decision)
        
        return decisions
    
    def _estimate_player_salary(self, player: Player,
                                overall: Optional[float] = None) -> int:
        """Estimate fair market salary for a player.

        Delegates to salary_cap_system.base_ask_dollars (R5: the old
        duplicated band table is gone) so AI offers sit on the same smooth
        ask curve as user negotiations and FA asks -- the 2026 summer
        reset market (Makar $20.4M, Celebrini $18.8M, Carlsson $18M at 21,
        Kaprizov $17M) is what already-signed generation deals look like;
        new asks top out at $14M for a 99 OVR. Young stars are valued at
        star money, not bridged: waiting only raises their ask as the cap
        climbs, so the market pays them upfront. Demands flow through
        demand_for, so market-setter premiums still apply on top.
        """
        cap_sys = self._cap_system
        cap = cap_sys.current_cap if cap_sys else DEFAULT_CAP

        # Beta11 lane A: fair-market estimate prices off public
        # perceived value like every other ask path (see _player_ask);
        # the legacy `overall` argument no longer feeds pricing.
        try:
            from salary_cap_system import market_pricing_overall as _mpo2
            ovr100 = int(_mpo2(player))
        except Exception:
            ovr100 = 75
        age = player.age

        # Category mirrors PlayerGenerator.determine_contract_info, except
        # stars are priced as stars at any age -- a 21-year-old franchise
        # player coming off his ELC asks star money, not another ELC.
        # A player can only sign one ELC: if his current deal is
        # entry-level, the ELC band below does not apply -- the extension
        # is a second contract priced on the regular youth curve.
        # R5 (2026-10-14): single source of truth. The AI estimate used to
        # duplicate base_ask_dollars' band table here (90+ $9-13.5M, 95+
        # $14-19M, hard youth/veteran edges) -- the duplication is how the
        # salary cliffs survived in this path. It now calls
        # base_ask_dollars directly: one smooth curve (max $0.6M per OVR
        # point, top $14M at 99 OVR) for AI offers, user talks and FA asks
        # alike. Young stars still get star money: the youth ramp lands on
        # the $9M core at 89 OVR, so 89+ asks are undiscounted at any age;
        # a player currently on an ELC asks second-contract money.
        try:
            _on_elc = bool(getattr(getattr(player, "contract", None),
                                   "entry_level", False))
        except Exception:
            _on_elc = False
        pos = player.primary_position
        pos_name = pos.value if hasattr(pos, "value") else str(pos)
        try:
            from salary_cap_system import base_ask_dollars as _bad
            base_salary = _bad(ovr100, age, _on_elc, pos_name)
        except Exception:
            base_salary = 1_000_000

        # Convert to cap % so demands scale with the cap (divide by
        # the 2026 band cap, NOT the live cap -- live/live cancelled
        # and froze asks at 2026 dollars, S2), then apply any
        # market-setter premium through the single choke point.
        from salary_cap_system import base_ask_cap_pct as _bacp
        base_cap_pct = _bacp(ovr100, age, _on_elc, pos_name, cap)
        if cap_sys:
            league = getattr(self, "_league_ref", None)
            season = getattr(league, "season_year", 0) if league else 0
            try:
                from salary_cap_system import fa_market_scarcity as _fms2
                _scarc2 = float(_fms2(league, pos_name).get("multiplier", 1.0))
            except Exception:
                _scarc2 = 1.0
            salary = cap_sys.demand_for(base_cap_pct, ovr100, pos_name,
                                        age, season, scarcity=_scarc2)
        else:
            salary = int(base_salary)

        # Clamp: league min to 20% of cap (NHL max)
        return max(min(int(salary), int(cap * 0.20)), 750_000)
    
    def _determine_contract_length(self, player: Player, strategy: TeamStrategy,
                                   perceiver_team=None) -> int:
        """Determine appropriate contract length.

        Young stars get max term up front -- the 2026 market pays for
        prime years early (Cooley 8x$80M at 21, Carlsson offered 8x$84M
        at 21, Gauthier 6x$13.5M) because waiting a year only raises the
        ask as the cap climbs. The CBA's longest deal is now seven years. Prompt-pack lane C: the star tier is the
        perceiver's scout belief (exact for own players via
        belief_overall), never sealed truth for a free agent.
        """
        try:
            from scouting_profiles import belief_overall as _bo_ct
            ovr100 = int(round(float(_bo_ct(player, team=perceiver_team))))
        except Exception:
            ovr100 = 75
        # Tier-based (Muck 2026-10-01): young Elite+ gets max term.
        try:
            from attribute_composites import talent_tier as _tt_ct
            from attribute_composites import tier_index as _tix_ct
            _star_tier = _tix_ct(_tt_ct(ovr100)) <= 1
        except Exception:
            _star_tier = ovr100 >= 84  # RE-ANCHOR Elite floor
        if player.age <= 24 and _star_tier:
            _term = random.randint(6, 7)  # Lock up the young star now
        elif player.age < 26:
            _term = random.randint(2, 5)  # Bridge or long-term for youth
        elif player.age < 30:
            _term = random.randint(3, 7)  # Prime years
        else:
            _term = random.randint(1, 3)  # Short term for veterans
        # Rolling planner term cap: no deep-past-cliff deals, shorter
        # bridges into cap pressure / a ready prospect's chair.
        try:
            import ai_squad_planner as _asp
            if _asp.planner_enabled():
                _plan = getattr(self, "_squad_plans", {}).get(
                    getattr(perceiver_team, "team_name", ""))
                _term = min(_term, _asp.term_cap(
                    _plan, player, perceiver_team))
        except Exception:
            pass
        return max(1, _term)
    
    def _calculate_fa_priority(self, player: Player, strategy: TeamStrategy,
                               team: Team,
                               overall: Optional[float] = None) -> float:
        """Calculate how much a team wants a free agent"""
        priority = 0.0
        ovr = overall if overall is not None else player.overall_rating()

        # Position need bonus
        if _need_position(player) in strategy.position_needs:
            priority += 0.4

        # Overall rating bonus
        # From a depth player (66) to a star (84).
        priority += 0.3 * max(0.0, min(1.0, (ovr - 66) / 18))

        # Age preference
        if strategy.prefer_youth and player.age < 26:
            priority += 0.2
        elif strategy.prefer_experience and player.age > 28:
            priority += 0.2

        # Strategic fit
        if strategy.priority == ManagementPriority.CONTEND and ovr > 81:  # RE-ANCHOR -4
            priority += 0.2
        elif strategy.priority == ManagementPriority.REBUILD and player.age < 24:
            priority += 0.2

        # Rolling planner: projected need + age-curve value over the
        # term, minus prospect-blocking, cap-horizon and contract-
        # slot pressure. Bounded +-0.25, fog-only inputs.
        try:
            import ai_squad_planner as _asp
            _plan = getattr(self, "_squad_plans", {}).get(
                getattr(team, "team_name", ""))
            priority += _asp.fa_priority_adjustment(_plan, player, team)
        except Exception:
            pass

        return max(0.0, min(priority, 1.0))
    
    def _should_extend_player(self, player: Player, strategy: TeamStrategy,
                              team=None) -> bool:
        """Determine if a player should be extended"""
        # Core players (high overall) should usually be extended.
        # Tier-based (Muck 2026-10-01): Very good+ reads "core".
        try:
            from attribute_composites import talent_tier as _tt_x
            from attribute_composites import tier_index as _tix_x
            if _tix_x(_tt_x(player.overall_rating())) <= 2:
                return True
        except Exception:
            if player.overall_rating() > 81:  # RE-ANCHOR -4
                return True
        
        # Age considerations
        if strategy.prefer_youth and player.age > 30:
            return False
        if strategy.prefer_experience and player.age < 23:
            return False
        
        # Rolling planner (non-core only; core returned above): a
        # declining veteran at a surplus position with a ready
        # prospect behind him, or a depth deal burning a contract
        # slot under slot pressure, is let walk -- the chair and the
        # slot are the prospect's.
        try:
            import ai_squad_planner as _asp
            if _asp.planner_enabled() and team is not None:
                _plan = getattr(self, "_squad_plans", {}).get(
                    getattr(team, "team_name", ""))
                if _plan is not None:
                    if (player.age >= 31
                            and _plan.blocking(player) >= 0.45
                            and _plan.need(player, 1) < 0.35):
                        return False
                    if (_plan.contract_slot_pressure > 0.92
                            and player.age >= 29
                            and _asp.perceived_ovr(player, team) < 76.0):
                        return False
        except Exception:
            pass

        # Strategic fit
        if strategy.priority == ManagementPriority.REBUILD:
            return player.age < 26  # Only extend young players
        elif strategy.priority == ManagementPriority.CONTEND:
            return player.overall_rating() >= 72  # regulars and up

        return player.overall_rating() >= 69  # anyone who can hold a job
    
    def _create_veteran_trade_offer(self, veteran: Player, team: Team,
                                  strategy: TeamStrategy, current_date: date,
                                  ask_discount: float = 0.0) -> Optional[AIDecision]:
        """Create a trade offer for a veteran player.

        ask_discount (0.0-0.3): panic/urgency discount from _sell_pressure.
        A pressured, low-skill GM accepts less than full value; a skilled
        GM holds for value (discount 0.0). Carried through to the market
        listing's ask.
        """
        if strategy.trade_preference == TradePreference.CONSERVATIVE:
            return None
        
        # PROACTIVE FLOOR INTELLIGENCE: A GM does not trade away salary
        # if it would drop the club below the salary floor without a plan
        # to replace it. Check the post-trade payroll before offering.
        try:
            from salary_cap_system import salary_floor_for_team, total_cap_charge
            vet_salary = int(getattr(getattr(veteran, "contract", None),
                                     "salary", 0) or 0)
            current_payroll = int(total_cap_charge(team) or 0)
            # If trading this veteran (for picks/prospects, i.e. no salary
            # coming back) would drop us below the floor, don't do it --
            # unless we're already planning floor-compliance signings.
            # A rebuilding GM still respects the hard league rule.
            if current_payroll - vet_salary < salary_floor_for_team(team):
                # Would violate the floor: only proceed if we can
                # immediately sign a replacement (FA pool has options).
                league = getattr(self, "_league_ref", None)
                fa_pool = getattr(league, "free_agents", []) if league else []
                # Need at least one affordable FA to backfill; otherwise
                # the trade is blocked by floor intelligence.
                if not fa_pool:
                    return None
        except Exception:
            pass
        
        return AIDecision(
            team_name=team.team_name,
            decision_type="trade_offer_veteran",
            target_player=veteran,
            offer_details={
                "seeking": "picks_prospects",
                "willingness": strategy.trade_preference.value,
                "ask_discount": max(0.0, min(0.3, float(ask_discount or 0.0))),
            },
            priority_score=0.7,
            reasoning=f"Rebuilding - trading veteran for future assets",
            timestamp=current_date
        )
    
    def _create_acquisition_offer(self, team: Team, strategy: TeamStrategy,
                                all_teams: List[Team], current_date: date) -> Optional[AIDecision]:
        """Create an offer to acquire a needed player"""
        if not strategy.position_needs:
            return None
        
        target_position = strategy.position_needs[0]
        
        return AIDecision(
            team_name=team.team_name,
            decision_type="trade_seek_player",
            target_player=None,  # Will be determined by trade logic
            offer_details={
                "position_needed": target_position.value,
                "max_salary": self._budget_limit_live(team, strategy) * 0.15,
                "assets_available": "picks_prospects_players"
            },
            priority_score=0.8,
            reasoning=f"Contending - need {target_position.value}",
            timestamp=current_date
        )
    
    def get_team_strategy(self, team_name: str) -> Optional[TeamStrategy]:
        """Get the AI strategy for a specific team"""
        return self.team_strategies.get(team_name)
    
    def get_recent_decisions(self, team_name: str = None, days: int = 30) -> List[AIDecision]:
        """Get recent AI decisions, optionally filtered by team"""
        # Decisions are stamped with game dates; measure from the newest.
        if not self.decision_history:
            return []
        today = (getattr(self, "_current_date", None)
                 or max(d.timestamp for d in self.decision_history))
        cutoff_date = today - timedelta(days=days)
        
        recent = [d for d in self.decision_history if d.timestamp >= cutoff_date]
        
        if team_name:
            recent = [d for d in recent if d.team_name == team_name]
        
        return recent


def test_ai_system():
    """Test the AI team management system"""
    print("🤖 Testing AI Team Management System...")
    print("=" * 60)
    
    # Create test teams
    from game_classes import Team
    
    test_teams = []
    team_names = ["Boston Bruins", "Buffalo Sabres", "Montreal Canadiens", "Toronto Maple Leafs"]
    
    for name in team_names:
        team = Team(name, "Eastern", "Atlantic", "Test Division")
        
        # Create test roster
        team.roster = []
        for i in range(20):
            pos_options = [PlayerPosition.CENTER, PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING,
                          PlayerPosition.DEFENSE, PlayerPosition.GOALIE]
            weights = [4, 4, 4, 6, 2] if i < 20 else [1, 1, 1, 1, 1]
            
            player = Player(
                first_name=f"Test{i}",
                last_name=f"Player{i}",
                age=random.randint(18, 38),
                primary_position=random.choices(pos_options, weights=weights)[0]
            )
            
            # Set some basic attributes for overall rating calculation
            for attr in ['skating', 'shooting', 'passing', 'checking', 'defense', 'hockey_iq']:
                setattr(player, attr, random.randint(60, 95))
            
            team.roster.append(player)
        
        team.ahl_roster = []
        team.prospects = []
        test_teams.append(team)
    
    # Test AI system
    ai_manager = AITeamManager()
    
    print("📋 Initializing team strategies...")
    ai_manager.initialize_team_strategies(test_teams)
    
    print("\n🔄 Processing daily decisions...")
    current_date = date.today()
    
    # Create some test free agents
    free_agents = []
    for i in range(10):
        fa = Player(
            first_name=f"Free",
            last_name=f"Agent{i}",
            age=random.randint(22, 34),
            primary_position=random.choice(list(PlayerPosition))
        )
        for attr in ['skating', 'shooting', 'passing', 'checking', 'defense', 'hockey_iq']:
            setattr(fa, attr, random.randint(65, 90))
        free_agents.append(fa)
    
    decisions = ai_manager.process_daily_decisions(test_teams, free_agents, current_date)
    
    print(f"\n📊 AI made {len(decisions)} decisions:")
    for decision in decisions:
        print(f"  {decision.team_name}: {decision.decision_type}")
        if decision.target_player:
            print(f"    Target: {decision.target_player.full_name} ({decision.target_player.primary_position.value})")
        print(f"    Reasoning: {decision.reasoning}")
        print(f"    Priority Score: {decision.priority_score:.2f}")
        print()
    
    print("✅ AI Team Management System test complete!")
    
    # Test strategy retrieval
    print("\n📈 Sample Team Strategy (Buffalo Sabres):")
    strategy = ai_manager.get_team_strategy("Buffalo Sabres")
    if strategy:
        print(f"  Priority: {strategy.priority.value}")
        print(f"  Trade Preference: {strategy.trade_preference.value}")
        print(f"  Budget Limit: ${strategy.budget_limit:,}")
        print(f"  Position Needs: {[pos.value for pos in strategy.position_needs]}")
        print(f"  Prefer Youth: {strategy.prefer_youth}")
        print(f"  Risk Tolerance: {strategy.risk_tolerance:.2f}")
    
    return ai_manager


if __name__ == "__main__":
    test_ai_system()
