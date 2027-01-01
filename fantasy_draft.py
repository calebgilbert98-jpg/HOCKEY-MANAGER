# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""
Comprehensive Fantasy Draft System for Hockey Manager
This module provides an interactive fantasy draft experience with team selection,
player pools, draft visualization, and comprehensive draft management.
"""
# PD-30 cleanup tranche 2 (2026-12-31): the Tk view (FantasyDraftView
# + the standalone-browser helpers, ~5,000 lines) moved verbatim to
# fantasy_draft_view.py -- step 1 of GOD_MODULE_EXTRACTION_PLAN.md.
# This module is now the Tk-free core (manager/session/audit) the
# native bundle actually imports; it no longer needs the guarded
# tkinter/customtkinter stub imports or popup_system, which moved
# with the view. FantasyDraftView/_browser_return_nav/_browser_pick
# stay reachable as fantasy_draft attributes via the lazy re-export
# at the bottom of this file (legacy Tk main imports the view from
# here), so no caller changes.
import random
from typing import List, Dict, Optional
from dataclasses import dataclass
import game_classes
from game_classes import Player, Team, PlayerPosition
from game_classes import debug_print

def _tier_label(player):
    """User-facing talent tier label (never the numeric overall).

    Muck's directive 2026-10-01: numeric overall is presentation-hidden
    everywhere; the tier table lives in attribute_composites only.
    """
    try:
        from attribute_composites import talent_tier_for_player
        return talent_tier_for_player(player)
    except Exception:
        return "?"

def _salary_floor() -> int:
    """The league's payroll floor today (it moves with the cap)."""
    import salary_cap_system
    return salary_cap_system.SALARY_CAP_FLOOR


def quotas_for_rounds(rounds):
    """F/D/G roster quotas for a fantasy draft of `rounds` rounds.

    ONE source: AI drafting, user-pick legality, projected lines and
    the pending-draft preview all read this (the preview used to
    hardcode 26/14/4 = 44 quotas for a 40-round draft). Quotas sum
    to `rounds`, so drafting past a quota necessarily leaves another
    group short -- that is what pick legality enforces."""
    target = int(rounds or 40)
    if target < 12:   # a very short pool: no room for full depth anywhere
        g, d = target // 8, round(target * 0.3)
        return {"F": target - d - g, "D": d, "G": g}
    g = 2 if target <= 24 else 3 if target <= 36 else 4
    d = round(4 + (14 - 4) * max(0, target - 15) / 29) if target > 15 else 4
    return {"F": target - d - g, "D": d, "G": g}


@dataclass
class DraftPick:
    """Represents a single draft pick"""
    round_num: int
    pick_num: int
    overall_pick: int
    team: Team
    player: Optional[Player] = None
    
@dataclass
class DraftConfiguration:
    """Configuration settings for the draft"""
    rounds: int = 40  # Deep fantasy draft with minor league and prospects
    serpentine: bool = True
    protected_players: int = 0  # Number of players each team can protect
    salary_cap_enabled: bool = True
    # Pool top-up (Chris/Caleb confirmed design): a pool smaller
    # than rounds x teams is topped up with generated depth fillers
    # so the draft always runs its full rounds, instead of the
    # shortened draft. Fillers are labelled generated_filler.
    top_up_pool: bool = True
    # NOTE: no trading in fantasy drafts, by design. (A stale
    # trade_deadline_round field was removed 2026-09-28: it was never read
    # anywhere and wrongly implied pick trading existed.)
    draft_order_type: str = "Randomized"  # Type of draft order used
    
@dataclass
class TeamDraftStrategy:
    """AI drafting strategy for each team"""
    team: Team
    risk_tolerance: float = 0.5  # 0.0 (conservative) to 1.0 (aggressive)
    youth_preference: float = 0.5  # 0.0 (veterans) to 1.0 (young players)
    needs_vs_bpa: float = 0.6  # 0.0 (always BPA) to 1.0 (always needs)
    position_weights: Dict[str, float] = None  # Custom position priorities
    
    def __post_init__(self):
        if self.position_weights is None:
            # Default balanced approach
            self.position_weights = {
                'C': 1.0, 'LW': 0.9, 'RW': 0.9,
                'LD': 1.1, 'RD': 1.1, 'G': 1.2
            }
    
class FantasyDraftManager:
    """Manages the fantasy draft logic and data"""

    # Cap-awareness model for AI drafting: the first _CAP_CORE_SIZE picks
    # are the cap-relevant NHL core; the rest is AHL depth. Remaining
    # unfilled core slots are assumed to cost _DEPTH_FILL_RATE each, so the
    # AI can project its final payroll and prefer value as the cap fills.
    # This is a soft nudge only -- the draft never enforces compliance.
    _CAP_CORE_SIZE = 23
    _DEPTH_FILL_RATE = 1_500_000
    # League-minimum reserve per unfilled core slot (the AI
    # affordability rule), shared by pick legality for every club.
    _MIN_RESERVE = 775_000
    # Information-revealing undos (rewind >= 1 AI pick) per draft.
    # PD-21 ruling 3 (already implemented pre-PD21, verified by
    # tests/test_pd21_exploit_rulings.py): max 3, deterministic
    # replay -- undo is misclick protection, not draft scouting.
    UNDO_LIMIT = 3
    PICK_SWAP_LIMIT = 3

    @staticmethod
    def _dedupe_players(players):
        """First occurrence per player id. Duplicate pool entries
        (same player on roster + AHL list, headless collection does
        not dedupe) are one draftable player: get_available_players
        filters by id, so counting them twice inflates the pool,
        the available count, and the slot cap."""
        seen, out = set(), []
        for p in players or []:
            pid = getattr(p, "id", None)
            try:
                key = pid if pid is not None else id(p)
                if key in seen:
                    continue
                seen.add(key)
            except Exception as _exc:
                debug_print("fantasy_draft.FantasyDraftManager._dedupe_players: suppressed", type(_exc).__name__, _exc)
            out.append(p)
        return out

    def __init__(self, teams: List[Team], all_players: List[Player], config: Optional[DraftConfiguration] = None):
        self.teams = teams
        self.all_players = self._dedupe_players(all_players)
        self.config = config or DraftConfiguration()
        self.draft_order = []
        self.draft_picks = []
        self.current_pick = 0
        self.team_strategies = {}
        self.draft_started = False  # Track if draft has begun
        # The human club, set by the binding view (the manager itself is
        # league-owned and view-agnostic). Used for YOUR-PICK highlighting.
        self.user_team = None
        # Audit fix: pause state is league-owned, like
        # auto_draft_in_flight. It used to be view-local and reset to
        # paused on every view construction, so returning from e.g.
        # View Staff stalled a running auto-draft. A fresh draft starts
        # paused; re-attaching a view preserves the manager's state.
        self.draft_paused = True
        self.auto_draft_in_flight = False
        # Generation guard against duplicate auto-draft chains: every
        # scheduled continuation captures the generation; bumping it
        # (pause, re-attach, a fresh external resume) makes any older
        # pending callback a no-op.
        self._auto_draft_gen = 0
        self._auto_draft_after_id = None
        # Perf root fix (Chris live: draft "not working at all"):
        # scoring rescanned every pick for every candidate on every
        # AI pick -- O(pool x picks) per pick, ~1280 picks, UI frozen
        # for minutes on Sim Rest / Advance. Incremental drafted-id
        # set + overall cache; per-pick team context built once in
        # make_ai_pick. Synthetic verification only ran ~30 picks to
        # the user turn with cheap fake players, so it never showed.
        self._drafted_ids = set()
        self._ovr_cache = {}
        # Pool-exhaustion guard: rounds x teams can exceed the pool
        # (32 x 40 = 1,280 slots vs a smaller collected pool). Slots
        # are capped at the unique pool size in setup_draft_picks;
        # planned_picks/pool_shortfall keep the shortfall visible
        # instead of stranding the draft on a pick nobody can fill.
        self.planned_picks = 0
        self.pool_shortfall = 0
        self.pool_topup = 0
        self.user_queue = []  # NHL14 tool pick queue/watchlist (ids)
        # Undo (always-on tool feature, bounded): rewinding past AI
        # picks used to reroll them with fresh RNG, unlimited times.
        # Now: an undo that rewinds AI picks records them and the AI
        # deterministically re-takes the same player at the same slot
        # on redo (unless the user sniped him), and at most
        # UNDO_LIMIT such information-revealing undos per draft.
        # Undoing before any AI pick lands (misclick) is free.
        self.undo_count = 0
        self.pick_swaps = 0  # pick-slot swaps made, PICK_SWAP_LIMIT per draft
        self._undo_replay = {}  # overall_pick -> player_id (AI slots)
        # Draft-room controls (not startup settings): sensible defaults.
        self.room_live_rounds = 23
        self.room_timer_seconds = 0
        # Startup GM difficulty scales AI competence/temperature only;
        # personalities still come from existing in-game GM traits.
        self.gm_difficulty = "Normal"
        
        self.setup_draft_order()
        self._top_up_pool()
        # PD-09: fantasy pool (incl. top-up fillers / existing saves)
        # must carry dealt personality + ambition, not dataclass 0/"".
        try:
            import player_decision as _pd
            _pd.seed_identity_fields(self.all_players)
        except Exception as _exc:
            debug_print("fantasy_draft.FantasyDraftManager.__init__: suppressed", type(_exc).__name__, _exc)
        self.setup_draft_picks()
        self.setup_team_strategies()
        
    def setup_draft_order(self):
        """Set up draft order based on team performance (worst to best)"""
        # For fantasy draft, randomize order for fairness
        # In real game, this would be based on previous season standings
        self.draft_order = self.teams.copy()
        random.shuffle(self.draft_order)
        
        debug_print(f"DEBUG: Draft order established with {len(self.draft_order)} teams")
        
    def _unique_pool_size(self, players=None) -> int:
        """Distinct draftable players (duplicate pool entries with the
        same id are one player -- get_available_players filters by id,
        so duplicates can never fill two slots)."""
        seen = set()
        for p in (self.all_players if players is None else players) or []:
            pid = getattr(p, "id", None)
            try:
                seen.add(pid if pid is not None else id(p))
            except Exception:
                seen.add(id(p))
        return len(seen)

    def _top_up_pool(self):
        """Generate labelled depth fillers when the pool is short.

        Confirmed design over the shortened draft: full rounds
        always. Fillers come from the canonical PlayerGenerator at
        depth tiers (AHL prospect/veteran, junior elite) so they sit
        at the bottom of the pool, never displacing real players
        from the early rounds. Positions fill quota deficits first
        (quota F/D/G per club) so every club can dress
        a full org. Honest labelling: generated_filler flag +
        former_team, pool_topup count on the manager/journal, and
        audit_fantasy_draft surfaces it. Generation failure falls
        back to the shortened-draft guard, never a dead-end."""
        self.pool_topup = 0
        if not getattr(self.config, "top_up_pool", True):
            return
        planned = int(self.config.rounds or 0) * len(self.teams)
        short = planned - self._unique_pool_size()
        if short <= 0 or planned <= 0:
            return
        try:
            from player_generator import PlayerGenerator
            gen = PlayerGenerator()
            # Avoid name collisions with the real pool.
            for p in self.all_players:
                name = getattr(p, "full_name", None)
                if name:
                    gen.generated_names.add(str(name))
            quotas = self._quotas()
            need = {g: quotas[g] * len(self.teams) for g in quotas}
            have = {"F": 0, "D": 0, "G": 0}
            for p in self.all_players:
                have[self._pos_group(p)] += 1
            deficits = {g: max(0, need[g] - have[g]) for g in need}
            groups = []
            for g in ("G", "D", "F"):
                groups.extend([g] * min(deficits[g], short - len(groups)))
            cycle = (["F"] * quotas["F"] + ["D"] * quotas["D"]
                     + ["G"] * quotas["G"])
            i = 0
            while len(groups) < short:
                groups.append(cycle[i % len(cycle)]); i += 1
            pos_cycle = {
                "F": [PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
                      PlayerPosition.RIGHT_WING],
                "D": [PlayerPosition.LEFT_DEFENSE,
                      PlayerPosition.RIGHT_DEFENSE],
                "G": [PlayerPosition.GOALIE],
            }
            pos_i = {"F": 0, "D": 0, "G": 0}
            tiers = (["AHL_PROSPECT"] * 5 + ["AHL_VETERAN"] * 3
                     + ["JUNIOR_ELITE"] * 2)
            ages = (["YOUNG"] * 4 + ["PRIME"] * 4 + ["VETERAN"] * 2)
            existing_ids = {getattr(p, "id", None)
                            for p in self.all_players}
            fillers = []
            for n, group in enumerate(groups):
                pos = pos_cycle[group][pos_i[group] % len(pos_cycle[group])]
                pos_i[group] += 1
                player = gen.create_player(
                    skill_tier=tiers[n % len(tiers)],
                    age_category=ages[n % len(ages)],
                    position=pos, team_name="Available")
                while getattr(player, "id", None) in existing_ids:
                    player.id = next(game_classes.player_id_counter)
                existing_ids.add(player.id)
                player.generated_filler = True
                player.former_team = "Generated (pool top-up)"
                fillers.append(player)
            self.all_players.extend(fillers)
            self.pool_topup = len(fillers)
            debug_print(
                f"DEBUG: Fantasy pool top-up: generated "
                f"{self.pool_topup} filler(s) for {planned} picks")
        except Exception as e:
            debug_print(f"DEBUG: Fantasy pool top-up failed: {e}")
            self.pool_topup = 0

    def setup_draft_picks(self):
        """Create all draft picks in serpentine order.

        Slots are capped at the unique pool size: creating
        rounds x teams slots against a smaller pool guaranteed a
        silent dead-end once the pool emptied (make_ai_pick -> None,
        every advance loop broke and reported success, the draft
        never completed and pending never cleared). A short pool
        now means a shorter draft -- planned_picks/pool_shortfall
        record by how much, and audit_fantasy_draft surfaces it.
        The final round may be partial (snake order decides who
        gets the last picks, exactly as exhaustion would have)."""
        self.draft_picks = []
        overall_pick = 1
        planned = int(self.config.rounds or 0) * len(self.draft_order)
        limit = min(planned, self._unique_pool_size())
        self.planned_picks = planned
        self.pool_shortfall = planned - limit

        for round_num in range(1, self.config.rounds + 1):
            if len(self.draft_picks) >= limit:
                break
            # Serpentine: odd rounds go forward, even rounds go backward
            if self.config.serpentine and round_num % 2 == 0:
                team_order = list(reversed(self.draft_order))
            else:
                team_order = self.draft_order

            for pick_in_round, team in enumerate(team_order, 1):
                if len(self.draft_picks) >= limit:
                    break
                pick = DraftPick(
                    round_num=round_num,
                    pick_num=pick_in_round,
                    overall_pick=overall_pick,
                    team=team
                )
                self.draft_picks.append(pick)
                overall_pick += 1

        debug_print(f"DEBUG: Created {len(self.draft_picks)} total picks ({self.config.rounds} rounds)")
        if self.pool_shortfall:
            debug_print(
                f"DEBUG: Fantasy pool shortfall: {self._unique_pool_size()} "
                f"unique players for {planned} planned picks -- draft "
                f"shortened by {self.pool_shortfall} pick(s)")
    
    def setup_team_strategies(self):
        """AI draft behaviour from EXISTING in-game GM personality
        (Caleb: no separate difficulty/personality system). Reads the
        club's actual GM staff via ai_gm_identity: patience -> youth /
        potential weight, aggression -> risk/temperature, adaptability
        -> needs-vs-BPA. No GM staff -> neutral identity, not random."""
        try:
            from ai_gm_identity import gm_identity_from_staff
            from game_classes import StaffRole
        except Exception:
            gm_identity_from_staff = None
        for team in self.teams:
            identity = None
            if gm_identity_from_staff is not None:
                gm_staff = next((x for x in (getattr(team, "staff", []) or [])
                                 if getattr(x, "role", None) == StaffRole.GENERAL_MANAGER), None)
                identity = gm_identity_from_staff(team.team_name, gm_staff)
            if identity is not None:
                strategy = TeamDraftStrategy(
                    team=team,
                    risk_tolerance=float(identity.aggression),
                    youth_preference=float(identity.patience),
                    needs_vs_bpa=float(1.0 - identity.adaptability * 0.5),
                )
                strategy.gm_archetype = identity.archetype
                strategy.gm_name = identity.gm_name
            else:
                strategy = TeamDraftStrategy(team=team, risk_tolerance=0.5,
                                             youth_preference=0.5, needs_vs_bpa=0.6)
            
            # Adjust position weights based on team philosophy
            if strategy.youth_preference > 0.7:
                # Youth-focused teams prioritize skill positions
                strategy.position_weights['C'] = 1.2
                strategy.position_weights['G'] = 1.0
            elif strategy.risk_tolerance < 0.4:
                # Conservative teams prioritize defense and goaltending
                strategy.position_weights['LD'] = 1.3
                strategy.position_weights['RD'] = 1.3
                strategy.position_weights['G'] = 1.4
                
            # Use team name as key instead of team object (teams are not hashable)
            self.team_strategies[team.team_name] = strategy
            
        debug_print(f"DEBUG: Generated unique draft strategies for {len(self.team_strategies)} teams")
                
    def _overall(self, player) -> float:
        if not hasattr(self, "_ovr_cache"):
            self._ovr_cache = {}
        pid = getattr(player, "id", None)
        if pid is not None and pid in self._ovr_cache:
            return self._ovr_cache[pid]
        try:
            ovr = float(player.overall_rating())
        except Exception:
            ovr = 50.0
        if pid is not None:
            self._ovr_cache[pid] = ovr
        return ovr

    def get_available_players(self) -> List[Player]:
        """Get all players not yet drafted"""
        # Resync once if picks were committed outside make_pick
        # (loaded session / headless paths).
        if not hasattr(self, "_drafted_ids"):
            self._drafted_ids = set()
        if len(self._drafted_ids) < self.current_pick:
            self._drafted_ids = {pick.player.id for pick in self.draft_picks
                                 if pick.player}
        return [p for p in self.all_players
                if p.id not in self._drafted_ids]
        
    def pool_exhausted(self) -> bool:
        """True when nobody is left to draft. Distinct from a normal
        finish with leftovers: the pool ran dry, so any slots still
        open can never be filled."""
        try:
            return not self.get_available_players()
        except Exception:
            return False

    def get_current_pick(self) -> Optional[DraftPick]:
        """Get the current draft pick (None once the draft is over,
        including pool-exhaustion finishes with slots unfilled --
        no club is on the clock for a pick nobody can make)."""
        if self.current_pick < len(self.draft_picks) \
                and not self.pool_exhausted():
            return self.draft_picks[self.current_pick]
        return None
        
    def make_pick(self, player: Player, enforce_legality=False) -> bool:
        """Make a draft pick.

        Idempotent per overall pick number (BUG-2 fix): the pick commits
        exactly once. A repeated/double-clicked call for an overall that
        already has a player recorded is rejected, so re-entry or a
        double event can never double-process a slot.

        enforce_legality: human entry points pass True so cap/quota
        rules bind the user exactly as the AI pool filter binds AI
        clubs. AI/headless paths leave it False -- make_ai_pick
        already filters to legal picks, and the headless cap/floor
        guards may substitute a pick under their own rules; rejecting
        there would stall the sim loop instead of informing a human.
        """
        current_pick = self.get_current_pick()
        if current_pick:
            # Idempotency: this overall was already committed (e.g. a
            # double-click raced the first commit, or a stale view
            # re-fired). Never advance twice for one slot.
            if current_pick.player is not None:
                debug_print(f"DEBUG: Pick #{current_pick.overall_pick} "
                            f"already committed -- rejecting duplicate")
                return False
            # Check if player is available by ID instead of object identity
            available_players = self.get_available_players()
            available_player_ids = {p.id for p in available_players}
            
            if player.id in available_player_ids:
                # Find the actual player object from available players
                actual_player = next((p for p in available_players if p.id == player.id), None)
                if actual_player and enforce_legality:
                    _ok, _why = self.pick_legality(
                        current_pick.team, actual_player, available_players)
                    if not _ok:
                        debug_print(f"DEBUG: Pick blocked: {_why}")
                        return False
                if actual_player:
                    current_pick.player = actual_player
                    actual_player.team_name = current_pick.team.team_name
                    # A drafted player starts letter-less on his new club:
                    # no two-C rosters, no inherited captaincies. Letters
                    # are dealt at the start of preseason (user picks his
                    # own via the mandatory chooser; AI clubs auto-repair).
                    try:
                        actual_player.captaincy = ""
                        actual_player.captain_tenure_years = 0
                        actual_player.alternate_tenure_years = 0
                    except Exception as _exc:
                        debug_print("fantasy_draft.FantasyDraftManager.make_pick: suppressed", type(_exc).__name__, _exc)
                    self.current_pick += 1
                    if not hasattr(self, "_drafted_ids"):
                        self._drafted_ids = set()
                    self._drafted_ids.add(actual_player.id)
                    debug_print(f"DEBUG: Successfully drafted {actual_player.full_name} for {current_pick.team.team_name}")
                    return True
                else:
                    debug_print(f"DEBUG: Player {player.full_name} (ID: {player.id}) not found in available players")
            else:
                debug_print(f"DEBUG: Player {player.full_name} (ID: {player.id}) not available for drafting")
                debug_print(f"DEBUG: Available player count: {len(available_players)}")
        return False
        
    # -- pick legality: ONE cap/quota rule for user and AI ----------
    def _legality_ctx(self, team):
        drafted = self._team_drafted_players(team)
        counts = {"F": 0, "D": 0, "G": 0}
        for p in drafted:
            counts[self._pos_group(p)] += 1
        ranked = sorted(drafted, key=self._overall, reverse=True)
        core = ranked[:self._CAP_CORE_SIZE]
        return {
            "drafted": drafted, "counts": counts,
            "quotas": self._quotas(),
            "core_aav": sum(self._aav(p) for p in core),
            "core_floor_ovr": (self._overall(core[-1])
                               if len(core) >= self._CAP_CORE_SIZE
                               else None),
            "core_floor_aav": (self._aav(core[-1])
                               if len(core) >= self._CAP_CORE_SIZE
                               else 0.0),
            "cap": float(getattr(team, "salary_cap", 0) or 104_000_000),
            "cap_on": bool(getattr(self.config,
                                   "salary_cap_enabled", True)),
        }

    def _legal_with_ctx(self, ctx, player):
        """(ok, reason) raw rule, no pool-exhaustion escape."""
        grp = self._pos_group(player)
        if ctx["counts"][grp] >= ctx["quotas"][grp]:
            need = [g for g in "FDG"
                    if ctx["counts"][g] < ctx["quotas"][g]]
            return False, (
                f"{grp} quota full ({ctx['counts'][grp]}/"
                f"{ctx['quotas'][grp]}) -- quotas sum to the "
                f"{self.effective_rounds()} rounds, so another {grp} leaves "
                f"{'/'.join(need) or 'another group'} short. "
                f"Draft a {'/'.join(need) or 'different position'} instead.")
        if ctx["cap_on"]:
            # Cap basis = projected NHL core payroll: top-23-by-OVR
            # AAV after the pick (what normalize_post_draft_rosters
            # dresses and the floor measures) + league-minimum
            # reserve for each core slot still unfilled. A pricey
            # depth pick who cannot crack the top 23 buries in the
            # AHL and does not move the projection; a star drafted
            # late who WOULD crack it counts in full -- no
            # cheap-core-then-stars blowout.
            projected = self._projected_core(ctx, player)
            if projected > ctx["cap"]:
                return False, (
                    f"Cap: {getattr(player, 'full_name', 'he')} at "
                    f"${self._aav(player) / 1e6:.2f}M projects a "
                    f"${projected / 1e6:.1f}M core payroll (top-23 + "
                    f"minimum reserve) over the "
                    f"${ctx['cap'] / 1e6:.0f}M cap. Draft cheaper, or "
                    f"a player who won't crack your top 23.")
        return True, ""

    def _projected_core(self, ctx, player) -> float:
        """This club's core payroll if it takes him now."""
        if ctx["core_floor_ovr"] is None:
            n_core = min(self._CAP_CORE_SIZE, len(ctx["drafted"]) + 1)
            return (ctx["core_aav"] + self._aav(player)
                    + self._MIN_RESERVE * (self._CAP_CORE_SIZE - n_core))
        if self._overall(player) > ctx["core_floor_ovr"]:
            return (ctx["core_aav"] - ctx["core_floor_aav"]
                    + self._aav(player))
        return ctx["core_aav"]

    def _breach_with_ctx(self, ctx, player):
        """(quota_over, cap_over_dollars) -- how badly this pick
        breaks the rules; (0, 0) is legal. Cap basis as in
        _legal_with_ctx."""
        grp = self._pos_group(player)
        quota_over = 1 if ctx["counts"][grp] >= ctx["quotas"][grp] else 0
        cap_over = 0.0
        if ctx["cap_on"]:
            cap_over = max(0.0,
                           self._projected_core(ctx, player) - ctx["cap"])
        return quota_over, cap_over

    # When nothing is legal, only least-breach picks may proceed
    # (within this cap tolerance of the minimum breach). A blanket
    # escape let a club fill its cap then draft stars forever --
    # and AI clubs, handed the full pool, did exactly that.
    _BREACH_TOLERANCE = 500_000

    def legal_pool(self, team, available=None):
        """Available players this club may legally draft right now.
        When NOTHING is legal (pool exhaustion / cheapest remaining
        player still breaches), falls back to the least-breach
        subset so the draft proceeds without worsening the breach."""
        avail = (self.get_available_players() if available is None
                 else list(available))
        if not avail:
            return avail
        ctx = self._legality_ctx(team)
        breaches = [(self._breach_with_ctx(ctx, p), p) for p in avail]
        legal = [p for b, p in breaches if b == (0, 0.0)]
        if legal:
            return legal
        min_q = min(b[0] for b, _p in breaches)
        min_cap = min(b[1] for b, _p in breaches if b[0] == min_q)
        return [p for b, p in breaches
                if b[0] == min_q
                and b[1] <= min_cap + self._BREACH_TOLERANCE]

    def pick_legality(self, team, player, available=None):
        """(ok, human reason) for drafting `player` for `team` now.
        Escape hatch mirrors legal_pool: if no available player is
        legal, a least-breach pick is allowed rather than
        soft-locking -- but a star who breaches far worse than the
        cheapest option stays blocked."""
        ctx = self._legality_ctx(team)
        ok, why = self._legal_with_ctx(ctx, player)
        if ok:
            return True, ""
        avail = (self.get_available_players() if available is None
                 else available)
        breaches = [self._breach_with_ctx(ctx, p) for p in avail]
        if any(b == (0, 0.0) for b in breaches):
            return False, why
        if not breaches:
            return True, ""
        min_q = min(b[0] for b in breaches)
        min_cap = min(b[1] for b in breaches if b[0] == min_q)
        mine = self._breach_with_ctx(ctx, player)
        if mine[0] == min_q and mine[1] <= min_cap + self._BREACH_TOLERANCE:
            return True, ""
        return False, (why + " No fully legal pick remains, so only "
                       "the least-breach (cheapest / quota-filling) "
                       "options are allowed.")

    # -- bounded deterministic undo ----------------------------------
    def undo_last_user_pick(self, user_team=None):
        """Rewind to just before the user's last pick.

        Returns "" on success, else a human error. AI picks rewound
        are recorded in _undo_replay and deterministically re-taken
        at the same slot on redo (make_ai_pick), so undo cannot
        reroll AI outcomes; at most UNDO_LIMIT undos that rewind AI
        picks per draft. Undoing before any AI pick lands is a free
        misclick fix and does not spend the limit."""
        team = user_team or getattr(self, "user_team", None)
        if team is None:
            return "No user club set for undo."
        uname = getattr(team, "team_name", None)
        picks = self.draft_picks or []
        idx = None
        for i in range(min(self.current_pick, len(picks)) - 1, -1, -1):
            if (getattr(getattr(picks[i], "team", None),
                        "team_name", None) == uname
                    and picks[i].player):
                idx = i
                break
        if idx is None:
            return "No user pick to undo."
        rewound_ai = [pk for pk in picks[idx:self.current_pick]
                      if getattr(getattr(pk, "team", None),
                                 "team_name", None) != uname
                      and pk.player]
        if rewound_ai and int(getattr(self, "undo_count", 0) or 0) \
                >= self.UNDO_LIMIT:
            return (f"Undo limit reached ({self.UNDO_LIMIT} per draft "
                    f"once AI picks have landed). Undo stays free "
                    f"before the next AI pick.")
        replay = getattr(self, "_undo_replay", None)
        if replay is None:
            replay = self._undo_replay = {}
        for pk in picks[idx:self.current_pick]:
            pl = pk.player
            if pl is not None:
                if getattr(getattr(pk, "team", None),
                           "team_name", None) != uname:
                    replay[int(pk.overall_pick)] = getattr(pl, "id", None)
                for attr in ("roster", "ahl_roster", "prospects"):
                    lst = getattr(pk.team, attr, None)
                    if isinstance(lst, list) and pl in lst:
                        lst.remove(pl)
                if not hasattr(self, "_drafted_ids"):
                    self._drafted_ids = set()
                self._drafted_ids.discard(getattr(pl, "id", None))
                try:
                    pl.team_name = getattr(pl, "former_team", "") or ""
                except Exception as _exc:
                    debug_print("fantasy_draft.FantasyDraftManager.undo_last_user_pick: suppressed", type(_exc).__name__, _exc)
            pk.player = None
        self.current_pick = idx
        if rewound_ai:
            self.undo_count = int(getattr(self, "undo_count", 0) or 0) + 1
        return ""

    def is_draft_complete(self) -> bool:
        """Check if draft is complete.

        Complete when every slot is filled OR the pool is exhausted.
        The exhaustion arm covers pools that shrink after slot
        creation (duplicate-id collapse, players removed externally,
        a restored journal whose pool came back empty): without it
        every caller loop broke on make_ai_pick -> None, reported
        success, and left the draft pending forever with 0 players
        available. Terminate-on-exhaustion mirrors the entry draft
        (windows.py auto_pick: pool exhausted -> end_draft)."""
        if self.current_pick >= len(self.draft_picks):
            return True
        return self.pool_exhausted()
    
    def _team_drafted_players(self, team: Team):
        """Players this team has already drafted (in pick order)."""
        return [pick.player for pick in self.draft_picks
                if pick.team.team_name == team.team_name and pick.player]

    def _committed_cap(self, team: Team) -> float:
        """Total salary already committed by this team's draft picks."""
        total = 0.0
        for player in self._team_drafted_players(team):
            contract = getattr(player, 'contract', None)
            if contract is not None:
                total += float(getattr(contract, 'salary', 0) or 0)
        return total

    def _cap_pressure_factor(self, team: Team, player: Player,
                             ctx=None) -> float:
        """Soft cap-awareness for AI drafting.

        Projects the club's final payroll as committed salary + this
        player's salary + a depth rate for each unfilled core slot. While
        the projection fits under the cap the factor is 1.0 (draft the
        best player, period); as the projection pushes over, expensive
        players are progressively discounted so the AI leans into value
        deals and roster balance. Never blocks a pick -- the fantasy
        draft does not enforce cap compliance.
        """
        if not getattr(self.config, 'salary_cap_enabled', True):
            return 1.0
        contract = getattr(player, 'contract', None)
        salary = float(getattr(contract, 'salary', 0) or 0)
        if salary <= 0:
            return 1.0
        cap = float(getattr(team, 'salary_cap', 0) or 104_000_000)
        if ctx is not None:
            committed = ctx["committed"]
            picks_made = ctx["picks_made"]
        else:
            committed = self._committed_cap(team)
            picks_made = len(self._team_drafted_players(team))
        slots_left = max(0, self._CAP_CORE_SIZE - picks_made - 1)
        projected = committed + salary + self._DEPTH_FILL_RATE * slots_left
        if projected <= cap:
            return 1.0
        over_frac = (projected - cap) / cap
        return max(0.5, 1.0 - 2.0 * over_frac)

    def analyze_team_needs(self, team: Team) -> Dict[str, float]:
        """Analyze team's positional needs based on current draft picks"""
        # Count current picks by position
        position_counts = {
            'C': 0, 'LW': 0, 'RW': 0,
            'LD': 0, 'RD': 0, 'G': 0
        }
        
        # Count drafted players for this team
        team_picks = self._team_drafted_players(team)
        
        for player in team_picks:
            pos = player.primary_position.value
            if pos in position_counts:
                position_counts[pos] += 1
        
        # Calculate needs based on target roster composition
        target_composition = {
            'C': 4, 'LW': 4, 'RW': 4,  # 12 forwards
            'LD': 3, 'RD': 3,           # 6 defensemen  
            'G': 2                      # 2 goalies
        }
        
        needs = {}
        for pos, target in target_composition.items():
            current = position_counts[pos]
            # Need score: higher = more needed (0.0 to 2.0+)
            if current >= target:
                needs[pos] = 0.1  # Low need
            else:
                needs[pos] = (target - current) / target * 2.0
                
        return needs
    
    def calculate_player_draft_value(self, player: Player, team: Team, round_num: int, ctx=None) -> float:
        """Calculate a player's value for a specific team at a specific point"""
        strategy = self.team_strategies.get(team.team_name)
        if not strategy:
            return self._overall(player)  # Fallback

        base_value = self._overall(player)
        
        # Age factor (-15 to +15 points)
        age_factor = self.calculate_age_value(player.age, strategy.youth_preference)
        
        # Position need factor (0.5x to 2.0x multiplier)
        needs = ctx["needs"] if ctx is not None else self.analyze_team_needs(team)
        pos = player.primary_position.value
        need_multiplier = 1.0 + (needs.get(pos, 0.0) * strategy.needs_vs_bpa * 0.5)
        
        # Position weight from team strategy
        pos_weight = strategy.position_weights.get(pos, 1.0)
        
        # Draft position factor (later picks take more risks)
        risk_factor = 1.0
        if round_num > 5:  # Later rounds
            risk_factor = 1.0 + (strategy.risk_tolerance * 0.2)
            
        # Contract value factor - strategic element: value per dollar,
        # term flexibility, clause restrictions
        contract_factor = self.calculate_contract_value(
            player, round_num, ovr=base_value)

        # Cap-pressure factor: as the club's projected payroll approaches
        # the cap, expensive players are softly discounted so the AI
        # builds a balanced, affordable roster (never a hard block).
        cap_factor = self._cap_pressure_factor(team, player, ctx=ctx)

        # Combine all factors
        final_value = (base_value + age_factor) * need_multiplier * pos_weight * risk_factor * contract_factor * cap_factor
        
        return final_value
        
    def calculate_contract_value(self, player: Player, round_num: int,
                                 ovr=None) -> float:
        """Calculate contract value factor for strategic drafting"""
        if not hasattr(player, 'contract') or not player.contract:
            return 1.0  # Neutral if no contract info
            
        contract = player.contract
        salary = getattr(contract, 'salary', 750000)
        years = getattr(contract, 'years_remaining', 1)
        
        # Value per dollar calculation
        overall = ovr if ovr is not None else self._overall(player)
        
        # Expected value per million dollars
        if salary > 0:
            value_per_million = overall / (salary / 1000000)
        else:
            value_per_million = overall  # Free contract is valuable
        
        # Contract length factor
        if years >= 5:  # Long-term deals
            length_factor = 0.9  # Slightly risky
        elif years >= 3:
            length_factor = 1.0  # Good length
        elif years >= 2:
            length_factor = 1.05  # Short-term flexibility
        else:
            length_factor = 1.1  # Very flexible
            
        # Round-based contract importance
        if round_num <= 10:  # Early rounds - talent over contract
            contract_weight = 0.8
        elif round_num <= 25:  # Middle rounds - balanced consideration
            contract_weight = 1.0
        else:  # Late rounds - value hunting
            contract_weight = 1.3
            
        # Calculate final contract factor
        if value_per_million >= 15:  # Excellent value
            contract_factor = 1.0 + (contract_weight * 0.15)
        elif value_per_million >= 10:  # Good value
            contract_factor = 1.0 + (contract_weight * 0.05)
        elif value_per_million >= 5:  # Fair value
            contract_factor = 1.0
        elif value_per_million >= 3:  # Poor value
            contract_factor = 1.0 - (contract_weight * 0.1)
        else:  # Terrible value
            contract_factor = 1.0 - (contract_weight * 0.2)
            
        # Trade clause penalties
        if hasattr(contract, 'no_movement_clause') and contract.no_movement_clause:
            contract_factor *= 0.9  # NMC is restrictive
        elif hasattr(contract, 'no_trade_clause') and contract.no_trade_clause:
            contract_factor *= 0.95  # NTC somewhat restrictive
            
        return max(0.5, min(1.5, contract_factor))  # Keep factor reasonable
    
    def calculate_age_value(self, age: int, youth_preference: float) -> float:
        """Calculate age-based value adjustment"""
        if age <= 21:
            # Young players get bonus for potential
            return youth_preference * 10
        elif age <= 25:
            # Prime age players
            return 5
        elif age <= 29:
            # Solid veterans
            return 0
        else:
            # Older players penalized more by youth-focused teams
            penalty = (age - 29) * (youth_preference + 0.5) * 3
            return -penalty
    
    # -- NHL14 fantasy-draft tool logic (~/workspace/fantasy-draft-server
    # lib/cpu.js), adapted to Puck data. Caleb: logic should be
    # basically identical to that tool. Mapping: snake order (already),
    # market value = ovr + projected-peak blend + ceiling + youth -
    # decline - goalie discount; need = quota-pace deficit; cap =
    # surplus vs expected salary for value + affordability reserve;
    # endgame quotas hard; weighted-random among top 5 within 3 pts;
    # single-pass top-5 (tool measured 0.4s/1408 picks).
    _REALISATION = {18: 0.75, 19: 0.72, 20: 0.68, 21: 0.64, 22: 0.60,
                    23: 0.55, 24: 0.48, 25: 0.40, 26: 0.32, 27: 0.24,
                    28: 0.17, 29: 0.11, 30: 0.07}
    _GRADE_CAP = {"A+": 97, "A": 94, "A-": 92, "B+": 90, "B": 88,
                  "B-": 86, "C+": 84, "C": 82, "C-": 80, "D+": 78,
                  "D": 76, "D-": 74, "F": 70}

    def _potential_proxy(self, player, ovr):
        band = getattr(player, "potential_band", None)
        if isinstance(band, dict) and band.get("mu"):
            return float(band["mu"])
        grade = str(getattr(player, "potential_grade", "") or "").upper()
        if grade in self._GRADE_CAP:
            return float(self._GRADE_CAP[grade])
        pot = getattr(player, "potential", None)
        return float(pot) if pot else ovr

    @staticmethod
    def _pos_group(player):
        try:
            nm = player.primary_position.name
        except Exception:
            return "F"
        if nm == "GOALIE":
            return "G"
        if nm in ("LEFT_DEFENSE", "RIGHT_DEFENSE", "DEFENSE"):
            return "D"
        return "F"

    @staticmethod
    def _aav(player):
        c = getattr(player, "contract", None)
        if c is None:
            return 0.0
        hit = float(getattr(c, "salary", 0) or 0)
        hit += float(getattr(c, "signing_bonus", 0) or 0)
        hit -= float(getattr(player, "retained_amount", 0) or 0)
        return max(0.0, hit)

    @staticmethod
    def _expected_aav_m(market, age=27, sal_m=None):
        """Expected AAV ($M) for a market value -- ONE curve shared
        by AI picks and Assistant GM (Lane C 2026-12-29).

        Replaces (market-68)*0.55, which priced an 89 at $11.6M and
        called a $1M ELC star '$10.6M under market' (footage), so
        the Assistant chased cheap contracts over talent. Anchors
        match generation money (89 ~$8-9M expected, stars higher,
        depth near league minimum). An ELC-age player on ELC money
        is EXPECTED to be cheap -- expected = his actual AAV, no
        surplus mirage (the extension bill is a future problem,
        already priced via age/potential in market value)."""
        if sal_m is not None and age <= 24 and sal_m <= 1.15:
            return float(sal_m)
        pts = [(64, 0.85), (68, 1.1), (70, 1.5), (72, 2.1),
               (75, 3.2), (78, 4.6), (80, 5.6), (83, 7.2),
               (85, 7.8), (88, 9.0), (90, 10.8), (93, 13.8),
               (96, 16.5), (99, 18.5)]
        m = max(pts[0][0], min(pts[-1][0], float(market)))
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x0 <= m <= x1:
                return y0 + (y1 - y0) * (m - x0) / (x1 - x0)
        return pts[-1][1]

    def _quotas(self):
        # Tool quotas scaled to Puck's org draft (40 rds -> 23F/13D/4G).
        return quotas_for_rounds(self.effective_rounds())

    def effective_rounds(self) -> int:
        """Rounds this draft really has: a short pool means fewer than the
        settings asked for."""
        clubs = len(getattr(self, "draft_order", None) or [])
        slots = len(getattr(self, "draft_picks", None) or [])
        if not clubs or not slots:
            return int(self.config.rounds or 0)
        return -(-slots // clubs)

    def _ai_read(self, player, team):
        """(overall, potential) as this club's own scouts see him."""
        reads = self.__dict__.setdefault("_ai_reads", {})
        key = (team.team_name, player.id)
        if key not in reads:
            from scouting_profiles import (belief_overall_fail_closed,
                                           perceived_potential_grade)
            ovr = belief_overall_fail_closed(player, team=team)
            grade = str(perceived_potential_grade(player, team=team)
                        or "").upper()
            reads[key] = ovr, float(self._GRADE_CAP.get(grade, ovr))
        return reads[key]

    def make_ai_pick(self, team: Team) -> Optional[Player]:
        """AI pick, NHL14-tool logic (see above). Single pass, top 5."""
        available = self.get_available_players()
        current_pick = self.get_current_pick()
        if not available or not current_pick:
            return None
        # Deterministic undo replay: an AI pick rewound by undo is
        # re-taken at the same slot if he is still available, so
        # undo can never reroll AI outcomes. If the user sniped him
        # with the re-pick, the record is void and the club picks
        # fresh (bounded by UNDO_LIMIT).
        replay = getattr(self, "_undo_replay", None) or {}
        recorded = replay.pop(int(current_pick.overall_pick), None)
        if recorded is not None:
            for p in available:
                if getattr(p, "id", None) == recorded:
                    debug_print(f"DEBUG: {team.team_name} re-takes "
                                f"{p.full_name} (undo replay)")
                    return p
        team_picks = self._team_drafted_players(team)
        picks_made = len(team_picks)
        # His club's slots, which a short pool can cut below the rounds.
        target = max(picks_made + 1,
                     sum(1 for pick in self.draft_picks
                         if pick.team is team))
        progress = picks_made / max(1, target)
        quotas = self._quotas()
        counts = {"F": 0, "D": 0, "G": 0}
        for p in team_picks:
            counts[self._pos_group(p)] += 1
        committed = sum(self._aav(p) for p in team_picks)
        cap = float(getattr(team, "salary_cap", 0) or 104_000_000)
        cap_on = getattr(self.config, "salary_cap_enabled", True)
        # Floor projection: top-23-by-ovr AAV + $1.5M per unfilled core
        # slot (headless floor-guard basis, now in the shared path so
        # native/headless/sim-rest all behave the same).
        _floor = _salary_floor()
        ranked = sorted(team_picks, key=self._overall, reverse=True)[:23]
        floor_proj = (sum(self._aav(p) for p in ranked)
                      + 1_500_000 * max(0, 23 - len(ranked)))
        below_floor = cap_on and floor_proj < _floor + 1_000_000
        # Endgame quotas: remaining picks <= total deficit -> deficit
        # groups only (tool hard rule 2).
        remaining = target - picks_made
        deficits = {g: max(0, quotas[g] - counts[g]) for g in quotas}
        endgame = remaining <= sum(deficits.values())
        strategy = self.team_strategies.get(team.team_name)
        youth_w = strategy.youth_preference if strategy else 0.5

        from draft_engine import market_value, quota_need
        def score(player):
            ovr, pot = self._ai_read(player, team)
            age = int(getattr(player, "age", 27) or 27)
            grp = self._pos_group(player)
            market = market_value(ovr, pot, age, grp, youth_w=youth_w, potential_weight=0.15 + 0.45 * youth_w)
            need = quota_need(counts, quotas, picks_made, target, grp) * (0.6 + 0.8 * (strategy.needs_vs_bpa if strategy else 0.6))
            # Cap surplus vs expected salary for this market value.
            sal_m = self._aav(player) / 1e6
            cap_term = 0.0
            if cap_on:
                expected_m = self._expected_aav_m(market, age, sal_m)
                surplus_m = expected_m - sal_m
                # Bounded both ways: a bargain is worth ~1-1.5 market
                # points, never enough to draft cheap over good.
                cap_term = max(-2.5, min(1.5,
                                   surplus_m * (0.08 + 0.10 * progress)))
                # Affordability reserve: $0.775M per remaining core
                # slot must stay available (tool anti-blowout rule).
                core_left = max(0, 23 - picks_made - 1)
                if committed + sal_m * 1e6 > cap - 775_000 * core_left:
                    cap_term -= 14.0
                # Floor pressure: below projected floor, expensive
                # core players are worth more, not less (the old
                # value-hunting factor collapsed payrolls to ~$30M
                # vs a $78M floor -- day-1 perma-blocker).
                if below_floor and picks_made < 23:
                    urgency = 0.45 if picks_made < 12 else 0.85
                    cap_term += min(10.0, sal_m * urgency)
            return market + need + cap_term

        # Same hard cap/quota legality the user is held to (soft
        # score terms above still shape preference within the legal
        # pool). legal_pool falls back to the least bad picks when
        # nothing is legal, so the draft can never stall here.
        pool = self.legal_pool(team, available)
        if endgame:
            forced = [p for p in pool if deficits[self._pos_group(p)] > 0]
            if forced:
                pool = forced
        from draft_engine import weighted_top_choice
        from gm_difficulty import params as _gmd_params
        _temp = _gmd_params(getattr(self, "gm_difficulty", "Normal")).temp_scale
        selected = weighted_top_choice(
            ((score(p), p) for p in pool), progress=progress * (0.5 + (strategy.risk_tolerance if strategy else 0.5)),
            temp_scale=_temp)
        if selected is None:
            return None
        debug_print(f"DEBUG: {team.team_name} selects {selected.full_name}")
        return selected



    def projected_lines(self, team):
        """Live projected lines/roster from drafted players so far.
        Recomputed from picks every call, so it updates every pick.
        F1-4 (LW-C-RW), D1-3 (LD-RD), G1-2, extras, PP/PK units."""
        drafted = self._team_drafted_players(team)
        def pos(pl):
            try: return pl.primary_position.name
            except Exception: return ""
        def slot(pool, names):
            # best remaining at preferred position, else best remaining
            for nm in names:
                cand=[pl for pl in pool if pos(pl)==nm]
                if cand:
                    best=max(cand,key=self._overall); pool.remove(best); return best
            if pool:
                best=max(pool,key=self._overall); pool.remove(best); return best
            return None
        fw=sorted([pl for pl in drafted if self._pos_group(pl)=="F"],key=self._overall,reverse=True)
        df=sorted([pl for pl in drafted if self._pos_group(pl)=="D"],key=self._overall,reverse=True)
        gk=sorted([pl for pl in drafted if self._pos_group(pl)=="G"],key=self._overall,reverse=True)
        fpool, dpool = list(fw), list(df)
        lines={}
        for i in range(1,5):
            lines[f"F{i}"]=[slot(fpool,["LEFT_WING","CENTER","RIGHT_WING"]),
                            slot(fpool,["CENTER","LEFT_WING","RIGHT_WING"]),
                            slot(fpool,["RIGHT_WING","CENTER","LEFT_WING"])]
        for i in range(1,4):
            lines[f"D{i}"]=[slot(dpool,["LEFT_DEFENSE","RIGHT_DEFENSE"]),
                            slot(dpool,["RIGHT_DEFENSE","LEFT_DEFENSE"])]
        lines["G"]=[gk[0] if gk else None, gk[1] if len(gk)>1 else None]
        # PP: top 4F+1D / next 3F+2D by overall; PK top defensive-ish
        # proxy = overall among F/D not already double-counted heavily.
        pp_f, pp_d = list(fw), list(df)
        def take(pool,n):
            out=pool[:n]; del pool[:n]; return out
        lines["PP1"]=take(pp_f,4)+take(pp_d,1)
        lines["PP2"]=take(pp_f,3)+take(pp_d,2)
        pk_f, pk_d = list(fw), list(df)
        lines["PK1"]=take(pk_f,2)+take(pk_d,2)
        lines["PK2"]=take(pk_f,2)+take(pk_d,2)
        extras=fpool+dpool+gk[2:]
        committed=sum(self._aav(pl) for pl in drafted)
        top23=sorted(drafted,key=self._overall,reverse=True)[:23]
        counts={g:sum(1 for pl in drafted if self._pos_group(pl)==g) for g in "FDG"}
        return {"team":team.team_name,"lines":lines,"extras":extras,
                "roster":drafted,"counts":counts,"quotas":self._quotas(),
                "committed":committed,
                "cap":float(getattr(team,"salary_cap",0) or 104_000_000),
                "floor_payroll":sum(self._aav(pl) for pl in top23),
                "floor":_salary_floor(),"picks":len(drafted)}

    # -- NHL14 tool parity: queue/watchlist + Assistant GM ----------
    def queue_add(self, player_id):
        q = getattr(self, "user_queue", None)
        if q is None: q = self.user_queue = []
        pid = str(player_id)
        avail = {str(getattr(p, "id", "")) for p in self.get_available_players()}
        if pid not in avail or pid in q or len(q) >= 50:
            return False
        q.append(pid); return True

    def queue_remove(self, player_id):
        q = getattr(self, "user_queue", []) or []
        pid = str(player_id)
        if pid in q: q.remove(pid); return True
        return False

    def queue_move(self, player_id, delta):
        q = getattr(self, "user_queue", []) or []
        pid = str(player_id)
        if pid not in q: return False
        i = q.index(pid); j = max(0, min(len(q)-1, i+delta))
        q.insert(j, q.pop(i)); return True

    def queue_players(self):
        avail = {str(getattr(p, "id", "")): p for p in self.get_available_players()}
        q = [pid for pid in (getattr(self, "user_queue", []) or []) if pid in avail]
        self.user_queue = q
        return [avail[pid] for pid in q]

    def assistant_recommendations(self, team, n=5):
        """Assistant GM top-n with reasons, same market/need/cap terms
        as make_ai_pick (tool Assistant GM). Returns [(score, player, why)].

        Fog: this advises the HUMAN club, so it reads the club's
        scout belief (belief_overall_fail_closed + perceived grade),
        never sealed true OVR/potential -- ranking or "upside to ~X"
        off truth would leak the pool through the advice. Only
        legally draftable players are recommended."""
        from draft_engine import market_value, quota_need
        try:
            from scouting_profiles import (belief_overall_fail_closed,
                                           perceived_potential_grade)
        except Exception:
            belief_overall_fail_closed = None
            perceived_potential_grade = None
        avail = self.legal_pool(team)
        picks = self._team_drafted_players(team); made = len(picks)
        target = self.effective_rounds(); quotas = self._quotas()
        counts = {"F":0,"D":0,"G":0}
        for pl in picks: counts[self._pos_group(pl)] += 1
        committed = sum(self._aav(pl) for pl in picks)
        cap = float(getattr(team, "salary_cap", 0) or 104_000_000)
        strat = self.team_strategies.get(team.team_name)
        youth = strat.youth_preference if strat else 0.5
        out = []
        for pl in avail:
            if belief_overall_fail_closed is not None:
                ovr = float(belief_overall_fail_closed(pl, team=team))
            else:
                ovr = 70.0
            age = int(getattr(pl,"age",27) or 27)
            grade = ""
            if perceived_potential_grade is not None:
                try:
                    grade = str(perceived_potential_grade(
                        pl, team=team) or "").upper()
                except Exception:
                    grade = ""
            pot = float(self._GRADE_CAP.get(grade, ovr))
            grp = self._pos_group(pl)
            market = market_value(ovr, pot, age, grp, youth_w=youth)
            need = quota_need(counts, quotas, made, target, grp)
            sal_m = self._aav(pl)/1e6
            expected = self._expected_aav_m(market, age, sal_m)
            cap_term = max(-2.5, min(1.2, (expected-sal_m)*0.13))
            why = []
            if need > 0.5: why.append(f"fills {grp} need ({counts[grp]}/{quotas[grp]})")
            if pot - ovr >= 6: why.append(f"upside to ~{int(pot)}")
            if age <= 24 and sal_m <= 1.15 and ovr >= 80:
                why.append(f"star on ELC money (${sal_m:.1f}M)")
            elif expected - sal_m > 1.5:
                why.append(f"${expected-sal_m:.1f}M under market")
            if age <= 23: why.append(f"age {age}, prime ahead")
            if not why: why.append(f"market value {market:.0f} at {grp}")
            out.append((market+need+cap_term, pl, "; ".join(why[:2])))
        out.sort(key=lambda t: t[0], reverse=True)
        return out[:n]

    def _fit_under_cap(self, team, cap) -> None:
        """Send dear men down for cheaper ones until the club fits the cap:
        the draft only leans away from an expensive pick, never refuses it.
        The swap that fits at the least cost in quality goes first."""
        roster, farm = team.roster, getattr(team, "ahl_roster", None) or []
        for _ in range(self.NHL_ROSTER_MAX):
            over = sum(self._aav(p) for p in roster) - cap
            swaps = [(self._aav(out) - self._aav(new), out, new)
                     for out in roster for new in farm
                     if self._pos_group(out) == self._pos_group(new)
                     and self._aav(out) > self._aav(new)]
            if over <= 0 or not swaps:
                return
            enough = [s for s in swaps if s[0] >= over]
            _, out, new = min(
                enough, key=lambda s: (self._overall(s[1])
                                       - self._overall(s[2]), s[0])
            ) if enough else max(swaps, key=lambda s: s[0])
            roster[roster.index(out)] = new
            farm[farm.index(new)] = out

    def enforce_salary_floor(self, floor=None, cap=None):
        """Post-draft floor guarantee, shared native/headless.

        Normalize keeps best-23 by ovr, shedding expensive vets, so
        even a cap-shaped pool lands ~$70M vs the $78M floor and
        every club is day-1 blocked. Swap highest-AAV org players
        in for lowest-AAV roster players (same F/D/G group first,
        never below 2 goalies, never over cap) until the floor
        clears. Returns teams still below floor."""
        if not getattr(self.config, "salary_cap_enabled", True):
            return 0
        if floor is None:
            floor = _salary_floor()
        cap = cap or 104_000_000
        try:
            from game_classes import is_human_managed as _human
        except Exception:
            def _human(_t):
                return False
        below = 0
        for team in self.teams:
            if _human(team):
                # A person runs this club: count it, never sign for him.
                if sum(self._aav(p) for p in
                       (getattr(team, "roster", None) or [])) < floor:
                    below += 1
                continue
            roster = getattr(team, "roster", None) or []
            self._fit_under_cap(team, cap)
            org = []
            for attr in ("ahl_roster", "prospects"):
                lst = getattr(team, attr, None)
                if isinstance(lst, list):
                    org.extend((attr, p) for p in lst)
            # Undrafted pool: expensive vets the AI passed on are
            # free agents a real GM signs to clear the floor.
            try:
                org.extend((None, p)
                           for p in self.get_available_players())
            except Exception as _exc:
                debug_print("fantasy_draft.FantasyDraftManager.enforce_salary_floor: suppressed", type(_exc).__name__, _exc)
            def hit():
                return sum(self._aav(p) for p in roster)
            guard = 0
            while hit() < floor and org and guard < 23:
                guard += 1
                org.sort(key=lambda ap: self._aav(ap[1]), reverse=True)
                swapped = False
                for attr, cand in list(org):
                    if hit() - 775_000 + self._aav(cand) > cap:
                        continue
                    grp = self._pos_group(cand)
                    outs = [p for p in roster
                            if self._pos_group(p) == grp
                            and self._aav(p) < self._aav(cand)]
                    if not outs and grp != "G":
                        outs = [p for p in roster
                                if self._pos_group(p) != "G"
                                and self._aav(p) < self._aav(cand)]
                    if not outs:
                        continue
                    out = min(outs, key=self._aav)
                    roster.remove(out)
                    roster.append(cand)
                    cand.team_name = team.team_name
                    if attr is None:
                        # Signed FA: no other club can sign him too.
                        self._drafted_ids.add(cand.id)
                    dest = attr or "ahl_roster"
                    if attr is not None:
                        getattr(team, attr).remove(cand)
                    getattr(team, dest).append(out)
                    org.remove((attr, cand))
                    org.append((dest, out))
                    swapped = True
                    break
                if not swapped:
                    break
            if hit() < floor and not self._trade_up_to_floor(
                    team, floor, cap, _human):
                below += 1
        return below

    def _trade_up_to_floor(self, team, floor, cap, human) -> bool:
        """Nobody left to sign: swap with clubs that can spare the payroll.

        Same position group both ways, neither a person's club nor one the
        swap would put under the floor; of the swaps that do it, the one
        closest in ability."""
        def payroll(club):
            return sum(self._aav(p) for p in club.roster)
        for _ in range(23):
            need = floor - payroll(team)
            if need <= 0:
                return True
            swaps = []
            for other in self.teams:
                if other is team or human(other):
                    continue
                spare = payroll(other) - floor
                for theirs in other.roster:
                    for ours in team.roster:
                        gain = self._aav(theirs) - self._aav(ours)
                        if 0 < gain <= min(spare, need + cap - floor) and \
                                self._pos_group(theirs) == \
                                self._pos_group(ours):
                            gap = abs(self._overall(theirs)
                                      - self._overall(ours))
                            # One that is enough, else the biggest step.
                            swaps.append(((gain < need,
                                           gap if gain >= need else -gain),
                                          len(swaps), other, theirs, ours))
            if not swaps:
                return False
            _key, _n, other, theirs, ours = min(swaps, key=lambda s: s[:2])
            other.roster[other.roster.index(theirs)] = ours
            team.roster[team.roster.index(ours)] = theirs
            theirs.team_name, ours.team_name = (team.team_name,
                                                other.team_name)
        return payroll(team) >= floor

    # Real NHL roster limit.
    NHL_ROSTER_MAX = 23

    def assign_drafted_player(self, team: Team, player: Player) -> str:
        """Roster assignment shared by every pick site (UI + headless).

        Returns where the player landed: "roster", "ahl" or "prospects".
        The NHL roster caps at 23 (real league rule): once full, further
        picks go to the AHL, where their cap hit buries per the CBA.
        Previously every 40+ pick landed on the NHL roster, producing
        40-man rosters league-wide after a 40-round draft.
        """
        for _attr in ("roster", "ahl_roster", "prospects"):
            _lst = getattr(team, _attr, None)
            if isinstance(_lst, list) and player in _lst:
                return {"roster": "roster", "ahl_roster": "ahl",
                        "prospects": "prospects"}[_attr]
        try:
            r = player.overall_rating()
        except Exception:
            r = 50.0
        ros = getattr(team, "roster", None)
        if not isinstance(ros, list):
            ros = team.roster = []
        ahl = getattr(team, "ahl_roster", None)
        if not isinstance(ahl, list):
            ahl = team.ahl_roster = []
        pro = getattr(team, "prospects", None)
        if not isinstance(pro, list):
            pro = team.prospects = []
        if r >= 40 and len(ros) < self.NHL_ROSTER_MAX:
            ros.append(player)
            return "roster"
        if r >= 35:
            ahl.append(player)
            return "ahl"
        pro.append(player)
        return "prospects"

    def normalize_post_draft_rosters(self) -> None:
        """Post-draft soundness pass (called by complete_draft and headless
        flows). A 40-round draft leaves every club with 40 new players; the
        per-pick 23-cap keeps only the first 23, which can be a butchered
        shape (15 defensemen and 1 center). So the normalizer CONSTRUCTS
        each NHL roster from the whole organization pool the way a real GM
        finalizes cuts: 2-3 goalies, position floors (4C / 6W / 7D), the
        rest by overall, never over 23. Leftovers return to the AHL /
        prospects by the usual overall thresholds."""
        def _ovr(p):
            try:
                return p.overall_rating()
            except Exception:
                return 50.0

        def _goalie(p):
            try:
                return p.primary_position == PlayerPosition.GOALIE
            except Exception:
                return False

        def _pos_group(p):
            try:
                nm = p.primary_position.name
            except Exception:
                return "W"
            if nm == "GOALIE":
                return "G"
            if nm == "CENTER":
                return "C"
            if nm in ("LEFT_WING", "RIGHT_WING"):
                return "W"
            if nm in ("LEFT_DEFENSE", "RIGHT_DEFENSE", "DEFENSE"):
                return "D"
            return "W"

        for team in self.teams:
            ros = [p for p in (getattr(team, "roster", None) or [])]
            ahl = getattr(team, "ahl_roster", None)
            if not isinstance(ahl, list):
                ahl = team.ahl_roster = []
            pro = getattr(team, "prospects", None)
            if not isinstance(pro, list):
                pro = team.prospects = []
            pool = ros + ahl + pro
            if not pool:
                continue
            goalies = sorted([p for p in pool if _goalie(p)],
                             key=_ovr, reverse=True)
            skaters = sorted([p for p in pool if not _goalie(p)],
                             key=_ovr, reverse=True)
            new_ros, used = [], set()

            def _take(cands, k):
                got = []
                for p in cands:
                    if len(got) >= k:
                        break
                    if id(p) not in used:
                        used.add(id(p))
                        got.append(p)
                return got

            # goalies: 2, plus a 3rd when he's a real prospect (ovr >= 40)
            new_ros += _take(goalies, 2)
            if len(goalies) > 2 and _ovr(goalies[2]) >= 40:
                new_ros += _take([goalies[2]], 1)
            # position floors, best-first
            by_pos = {"C": [], "W": [], "D": []}
            for p in skaters:
                by_pos[_pos_group(p)].append(p)
            new_ros += _take(by_pos["C"], 4)
            new_ros += _take(by_pos["W"], 6)
            new_ros += _take(by_pos["D"], 7)
            # fill to 23 by overall
            new_ros += _take(skaters, self.NHL_ROSTER_MAX - len(new_ros))
            # leftovers back to AHL / prospects by overall
            new_ahl, new_pro = [], []
            for p in sorted(pool, key=_ovr, reverse=True):
                if id(p) in used:
                    continue
                if _ovr(p) >= 35:
                    new_ahl.append(p)
                else:
                    new_pro.append(p)
            team.roster, team.ahl_roster, team.prospects = \
                new_ros, new_ahl, new_pro
        # Critical-gap free agency: a club that drafted fewer than 2
        # goalies or 3 centers org-wide signs the best undrafted free
        # agents at those positions, exactly like a real GM would after
        # the draft. (The draft AI's needs signal can drown in its top-8
        # randomness over 40 rounds; this does not retune it.)
        try:
            undrafted = self.get_available_players()
        except Exception:
            undrafted = []
        fa_goalies = sorted([p for p in undrafted if _goalie(p)],
                            key=_ovr, reverse=True)
        fa_centers = sorted([p for p in undrafted
                             if _pos_group(p) == "C"],
                            key=_ovr, reverse=True)
        def _wing_side(p):
            try:
                nm = p.primary_position.name
            except Exception:
                return "W"
            if nm == "LEFT_WING":
                return "LW"
            if nm == "RIGHT_WING":
                return "RW"
            return "W"

        fa_pools = {
            "G": fa_goalies,
            "C": fa_centers,
            "W": sorted([p for p in undrafted if _pos_group(p) == "W"],
                        key=_ovr, reverse=True),
            "D": sorted([p for p in undrafted if _pos_group(p) == "D"],
                        key=_ovr, reverse=True),
        }
        # (group, floor): a real GM signs FAs to reach these. Wings get
        # a per-side floor first so a 1-LW/5-RW club signs a left winger,
        # then the combined floor tops up to six.
        floors = [("G", 2), ("C", 3), ("LW", 2), ("RW", 2), ("W", 6),
                  ("D", 6)]
        for team in self.teams:
            ros = team.roster
            ahl = team.ahl_roster
            if not isinstance(ahl, list):
                ahl = team.ahl_roster = []

            def _space():
                try:
                    from salary_cap_system import cap_breakdown
                    return cap_breakdown(team).get("space", 0)
                except Exception:
                    return getattr(team, "cap_space", 10 ** 9)

            def _salary(p):
                c = getattr(p, "contract", None)
                return int(getattr(c, "salary", 0) or 0)

            def _count(group):
                if group == "G":
                    return sum(1 for p in ros if _goalie(p))
                if group in ("LW", "RW"):
                    return sum(1 for p in ros if _wing_side(p) == group)
                return sum(1 for p in ros if _pos_group(p) == group)

            def _make_room():
                # demote the worst expendable skater to fit a FA
                # signing -- never a goalie or a center, the scarcest
                # positions
                cands = sorted(
                    [p for p in ros if not _goalie(p)
                     and _pos_group(p) != "C"], key=_ovr)
                if not cands:
                    return False
                out = cands[0]
                ros.remove(out)
                ahl.append(out)
                return True

            for group, floor in floors:
                if group in ("LW", "RW"):
                    # sign the best FA winger on the thin side only --
                    # no cross-side fallback (the combined W floor tops
                    # up regardless)
                    pool = sorted(
                        [p for p in fa_pools["W"]
                         if _wing_side(p) == group],
                        key=_ovr, reverse=True)
                else:
                    pool = fa_pools[group]
                while _count(group) < floor and pool:
                    if _salary(pool[0]) > _space():
                        break  # can't afford him; leave it to the GM
                    if len(ros) >= self.NHL_ROSTER_MAX and not _make_room():
                        break
                    signed = pool.pop(0)
                    # keep the shared W pool in sync for side fills
                    if group in ("LW", "RW") and signed in fa_pools["W"]:
                        fa_pools["W"].remove(signed)
                    ros.append(signed)

        # Fantasy draft leaves players contract-less (they were stripped
        # from their old clubs). Assign cap-sensible deals by overall so
        # the cap system, trade engine, and UFA logic work post-draft.
        # (Muck 2026-10-03: fantasy draft must assign contracts.)
        try:
            self._assign_post_draft_contracts()
        except Exception as _exc:
            debug_print("fantasy_draft.FantasyDraftManager.normalize_post_draft_rosters: suppressed", type(_exc).__name__, _exc)

    def _assign_post_draft_contracts(self) -> None:
        """Assign contracts to all drafted players lacking one. Never raises."""
        try:
            import random as _rand
            from game_classes import Contract
            def _for_ovr(o):
                c = Contract()
                try: o = float(o)
                except: o = 70.0
                if o >= 90: ch = _rand.uniform(9, 11)
                elif o >= 87: ch = _rand.uniform(7, 8.5)
                elif o >= 84: ch = _rand.uniform(5.5, 7)
                elif o >= 80: ch = _rand.uniform(4, 5.5)
                elif o >= 76: ch = _rand.uniform(2.8, 4)
                elif o >= 72: ch = _rand.uniform(1.8, 2.8)
                elif o >= 68: ch = _rand.uniform(1.2, 1.8)
                else: ch = _rand.uniform(0.775, 1.2)
                c.cap_hit = int(ch * 1e6); c.salary = int(ch * 1e6)
                c.years = _rand.randint(1, 5); c.years_remaining = c.years
                return c
            for t in (self.teams or []):
                # League-name variants ("NHL") are real in some
                # saves/builds -- the pool collector falls back for
                # them, so contracts must too, or nobody gets paid.
                if getattr(t, "league_name", "") not in (
                        "National Hockey League", "NHL", ""):
                    continue
                # Prospects too: a drafted prospect with no contract
                # broke signing/rights logic post-draft.
                for attr in ("roster", "ahl_roster", "prospects"):
                    for p in (getattr(t, attr, None) or []):
                        try:
                            con = getattr(p, "contract", None)
                            # Generated contracts carry salary/bonus
                            # with cap_hit unset (0): checking cap_hit
                            # alone overwrote EVERY drafted deal with
                            # a cheap ovr-band contract, collapsing
                            # pool payroll $3.67B -> $2.91B and
                            # floor-blocking every club.
                            if con is not None and (
                                    getattr(con, "cap_hit", 0)
                                    or getattr(con, "salary", 0)
                                    or getattr(con, "signing_bonus", 0)):
                                continue
                            try: o = p.overall_rating()
                            except: o = 70.0
                            p.contract = _for_ovr(o)
                        except Exception:
                            continue
        except Exception as _exc:
            debug_print("fantasy_draft.FantasyDraftManager._assign_post_draft_contracts: suppressed", type(_exc).__name__, _exc)

    # ------------------------------------------------------------------
    # League-owned session persistence (BUG-2 fix, 2026-09-30)
    # ------------------------------------------------------------------
    def to_state_dict(self, serialize_player) -> dict:
        """Derive the save/load journal for this draft (plain dicts only).

        serialize_player: save manager's _serialize_player. Drafted
        players ride on team rosters (serialized with the teams as usual);
        only the undrafted pool is carried here. Picks reference players
        by id so the load can re-resolve them against the rebuilt rosters.
        """
        try:
            cfg = self.config
            config_d = {
                'rounds': int(getattr(cfg, 'rounds', 40) or 40),
                'serpentine': bool(getattr(cfg, 'serpentine', True)),
                'draft_order_type': str(getattr(cfg, 'draft_order_type',
                                                'Randomized')),
                'salary_cap_enabled': bool(getattr(cfg, 'salary_cap_enabled',
                                                   True)),
            }
        except Exception:
            config_d = {'rounds': 40, 'serpentine': True,
                        'draft_order_type': 'Randomized',
                        'salary_cap_enabled': True}
        strategies = {}
        for name, strat in (self.team_strategies or {}).items():
            try:
                strategies[str(name)] = {
                    'risk_tolerance': float(getattr(strat, 'risk_tolerance',
                                                    0.5) or 0.5),
                    'youth_preference': float(getattr(strat, 'youth_preference',
                                                     0.5) or 0.5),
                    'needs_vs_bpa': float(getattr(strat, 'needs_vs_bpa',
                                                  0.6) or 0.6),
                    'position_weights': dict(getattr(strat, 'position_weights',
                                                     None) or {}),
                    'gm_archetype': str(getattr(strat, 'gm_archetype', '')
                                        or ''),
                    'gm_name': str(getattr(strat, 'gm_name', '') or ''),
                }
            except Exception:
                continue
        picks = []
        for pk in (self.draft_picks or []):
            if getattr(pk, 'player', None) is None:
                continue
            try:
                picks.append({
                    'overall': int(getattr(pk, 'overall_pick', 0) or 0),
                    'round': int(getattr(pk, 'round_num', 0) or 0),
                    'team': str(getattr(getattr(pk, 'team', None),
                                        'team_name', '') or ''),
                    'player_id': getattr(pk.player, 'id', None),
                })
            except Exception:
                continue
        pool = []
        try:
            for p in self.get_available_players():
                try:
                    d = serialize_player(p)
                except Exception:
                    d = None
                if d:
                    pool.append(d)
        except Exception:
            pool = []
        # Drafted players are NOT on any roster mid-draft (the flow
        # cleared rosters for redistribution), so the journal must carry
        # them too -- otherwise a mid-draft load could never re-resolve
        # the committed picks and would degrade to "unavailable".
        drafted = []
        try:
            for pk in (self.draft_picks or []):
                p = getattr(pk, 'player', None)
                if p is None:
                    continue
                try:
                    d = serialize_player(p)
                except Exception:
                    d = None
                if d:
                    drafted.append(d)
        except Exception:
            drafted = []
        return {
            'version': 1,
            'draft_started': bool(getattr(self, 'draft_started', False)),
            'draft_paused': bool(getattr(self, 'draft_paused', True)),
            'config': config_d,
            'draft_order': [str(getattr(t, 'team_name', '') or '')
                            for t in (self.draft_order or [])],
            'strategies': strategies,
            'current_pick': int(getattr(self, 'current_pick', 0) or 0),
            'picks': picks,
            'pool': pool,
            'drafted': drafted,
            'user_queue': list(getattr(self, 'user_queue', []) or []),
            'pick_owners': [str(getattr(getattr(pk,'team',None),'team_name','') or '')
                            for pk in (self.draft_picks or [])],
            'planned_picks': int(getattr(self, 'planned_picks', 0) or 0),
            'pool_shortfall': int(getattr(self, 'pool_shortfall', 0) or 0),
            'pool_topup': int(getattr(self, 'pool_topup', 0) or 0),
            'room_live_rounds': int(getattr(self, 'room_live_rounds', 23) or 23),
            'room_timer_seconds': int(getattr(self, 'room_timer_seconds', 0) or 0),
            'gm_difficulty': str(getattr(self, 'gm_difficulty', 'Normal') or 'Normal'),
            'undo_count': int(getattr(self, 'undo_count', 0) or 0),
            'room_epoch': int(getattr(self, 'room_epoch', 0) or 0),
            'pick_swaps': int(getattr(self, 'pick_swaps', 0) or 0),
            'undo_replay': {str(k): v for k, v in
                            (getattr(self, '_undo_replay', None)
                             or {}).items()},
        }

    @classmethod
    def from_state_dict(cls, state, league, restore_player):
        """Rebuild a live manager from a save journal (post-load).

        Teams resolve by name against the rebuilt league; drafted players
        resolve by id against the rebuilt team rosters; the undrafted pool
        is restored from the journal's serialized players. Raises
        ValueError when the journal can't be honored -- the caller must
        degrade to an honest "draft unavailable" state, never a fresh
        draft (which would silently restart and orphan prospects).
        """
        if not isinstance(state, dict):
            raise ValueError("fantasy draft journal is not a dict")
        teams_by_name = {}
        for t in (getattr(league, 'teams', None) or []):
            try:
                teams_by_name[str(getattr(t, 'team_name', ''))] = t
            except Exception:
                continue
        order_names = [str(n) for n in (state.get('draft_order') or [])]
        order_teams = []
        for n in order_names:
            t = teams_by_name.get(n)
            if t is None:
                raise ValueError(f"fantasy draft team missing: {n}")
            order_teams.append(t)
        if not order_teams:
            raise ValueError("fantasy draft journal has no draft order")
        cfg_d = state.get('config') or {}
        config = DraftConfiguration(
            rounds=int(cfg_d.get('rounds', 40) or 40),
            serpentine=bool(cfg_d.get('serpentine', True)),
            draft_order_type=str(cfg_d.get('draft_order_type',
                                           'Randomized')),
            salary_cap_enabled=bool(cfg_d.get('salary_cap_enabled', True)),
        )
        # Index every rostered player by id for identity preservation:
        # a pool player who already exists as a live restored object
        # (roster, or a drafted player below) must reuse THAT object --
        # restoring a second copy would orphan/duplicate him.
        rostered = {}
        for t in (getattr(league, 'teams', None) or []):
            for attr in ('roster', 'ahl_roster', 'prospects'):
                try:
                    lst = getattr(t, attr, None) or []
                except Exception:
                    lst = []
                for p in lst:
                    try:
                        pid = getattr(p, 'id', None)
                    except Exception:
                        pid = None
                    if pid is not None:
                        rostered.setdefault(pid, p)
        # Drafted players ride in the journal (they are roster-less
        # mid-draft). Restore each exactly once; these become the live
        # objects the picks reference.
        drafted_by_id = {}
        for d in (state.get('drafted') or []):
            if not isinstance(d, dict):
                continue
            try:
                pid = d.get('id')
            except Exception:
                pid = None
            if pid is None or pid in drafted_by_id or pid in rostered:
                continue
            try:
                p = restore_player(d)
            except Exception:
                p = None
            if p is not None:
                try:
                    if getattr(p, 'id', None) is None:
                        p.id = pid
                except Exception as _exc:
                    debug_print("fantasy_draft.FantasyDraftManager.from_state_dict: suppressed", type(_exc).__name__, _exc)
                drafted_by_id[pid] = p
        pool = []
        for d in (state.get('pool') or []):
            if not isinstance(d, dict):
                continue
            try:
                pid = d.get('id')
            except Exception:
                pid = None
            if pid is not None and pid in rostered:
                pool.append(rostered[pid])
                continue
            if pid is not None and pid in drafted_by_id:
                pool.append(drafted_by_id[pid])
                continue
            try:
                p = restore_player(d)
            except Exception:
                p = None
            if p is not None:
                pool.append(p)
        mgr = cls.__new__(cls)
        mgr.teams = order_teams
        mgr.config = config
        mgr.draft_order = list(order_teams)
        mgr.draft_picks = []
        mgr.current_pick = 0
        mgr.team_strategies = {}
        mgr.draft_started = bool(state.get('draft_started', False))
        # Old journals have no draft_paused: default paused, matching
        # the old always-paused-on-attach behaviour. A journal saved
        # while running restores unpaused; the re-attaching view kicks
        # the auto-draft chain back off (no chain survives a load).
        mgr.draft_paused = bool(state.get('draft_paused', True))
        mgr.auto_draft_in_flight = False
        mgr._auto_draft_gen = 0
        mgr._auto_draft_after_id = None
        mgr.user_team = None
        mgr.user_queue = list(state.get('user_queue') or [])
        mgr.room_live_rounds = int(state.get('room_live_rounds', 23) or 23)
        mgr.room_timer_seconds = int(state.get('room_timer_seconds', 0) or 0)
        mgr.gm_difficulty = str(state.get('gm_difficulty', 'Normal') or 'Normal')
        mgr.undo_count = int(state.get('undo_count', 0) or 0)
        mgr.room_epoch = int(state.get('room_epoch', 0) or 0)
        mgr.pick_swaps = int(state.get('pick_swaps', 0) or 0)
        mgr._undo_replay = {}
        for _k, _v in (state.get('undo_replay') or {}).items():
            try:
                mgr._undo_replay[int(_k)] = _v
            except Exception:
                continue
        # Strategies: plain numbers back into TeamDraftStrategy.
        for name, s in ((state.get('strategies') or {}).items()):
            try:
                t = teams_by_name.get(str(name))
                if t is None or not isinstance(s, dict):
                    continue
                strat = TeamDraftStrategy(
                    team=t,
                    risk_tolerance=float(s.get('risk_tolerance', 0.5)),
                    youth_preference=float(s.get('youth_preference', 0.5)),
                    needs_vs_bpa=float(s.get('needs_vs_bpa', 0.6)),
                )
                for _f in ('gm_archetype', 'gm_name'):
                    if s.get(_f):
                        setattr(strat, _f, s[_f])
                pw = s.get('position_weights')
                if isinstance(pw, dict) and pw:
                    strat.position_weights = {str(k): float(v)
                                              for k, v in pw.items()}
                mgr.team_strategies[str(name)] = strat
            except Exception:
                continue
        # Rebuild the pick slots in serpentine order (same construction as
        # setup_draft_picks), then replay the recorded picks.
        overall = 1
        for round_num in range(1, config.rounds + 1):
            if config.serpentine and round_num % 2 == 0:
                team_order = list(reversed(order_teams))
            else:
                team_order = order_teams
            for pick_in_round, team in enumerate(team_order, 1):
                mgr.draft_picks.append(DraftPick(
                    round_num=round_num, pick_num=pick_in_round,
                    overall_pick=overall, team=team))
                overall += 1
        # Traded future-pick ownership (old journals: serpentine default)
        _owners = state.get('pick_owners') or []
        for _i, _pk in enumerate(mgr.draft_picks):
            if _i < len(_owners) and _owners[_i] in teams_by_name:
                _pk.team = teams_by_name[_owners[_i]]
        by_overall = {p['overall']: p for p in (state.get('picks') or [])
                      if isinstance(p, dict)}
        drafted_ids = set()
        for pk in mgr.draft_picks:
            rec = by_overall.get(pk.overall_pick)
            if not rec:
                continue
            pid = rec.get('player_id')
            # Journal-restored drafted players first (they are roster-less
            # mid-draft); rostered fallback for robustness. Missing
            # entirely -> the journal can't be honored: fail loudly so the
            # caller degrades to "draft unavailable", never a silent fresh
            # draft over committed picks.
            player = drafted_by_id.get(pid)
            if player is None:
                player = rostered.get(pid)
            if player is None:
                raise ValueError(
                    f"fantasy draft pick #{pk.overall_pick}: drafted "
                    f"player id {pid!r} not found in journal or rosters")
            pk.player = player
            try:
                drafted_ids.add(getattr(player, 'id', pid))
            except Exception as _exc:
                debug_print("fantasy_draft.FantasyDraftManager.from_state_dict: suppressed", type(_exc).__name__, _exc)
        mgr.all_players = cls._dedupe_players(
            list(pool) + [drafted_by_id[pid]
                          for pid in drafted_ids
                          if pid in drafted_by_id])
        try:
            mgr.current_pick = int(state.get('current_pick', 0) or 0)
        except Exception:
            mgr.current_pick = 0
        mgr.current_pick = max(0, min(mgr.current_pick,
                                      len(mgr.draft_picks)))
        # Never trust a journal pointer past a hole: current is the
        # first empty slot (undo/corrupt saves can't skip picks).
        _first_empty = next((i for i, pk in enumerate(mgr.draft_picks)
                             if pk.player is None), len(mgr.draft_picks))
        mgr.current_pick = _first_empty
        mgr._drafted_ids = set(drafted_ids); mgr._ovr_cache = {}
        # Pool-exhaustion cap, same rule as setup_draft_picks: slots
        # beyond committed picks + unique available players can
        # never be filled. This also rescues pre-fix journals saved
        # in the dead-end state (full slot list, empty pool): they
        # restore truncated and read complete instead of stranding
        # the draft pending forever. Committed slots are never cut.
        _planned = int(config.rounds or 0) * len(order_teams)
        _committed = sum(1 for pk in mgr.draft_picks if pk.player)
        _last_committed = max(
            (i for i, pk in enumerate(mgr.draft_picks) if pk.player),
            default=-1)
        _available_ids = set()
        for _p in pool:
            _pid = getattr(_p, 'id', None)
            if _pid is not None and _pid not in drafted_ids:
                _available_ids.add(_pid)
        _limit = min(_planned,
                     max(_committed + len(_available_ids),
                         _last_committed + 1))
        mgr.pool_topup = int(state.get('pool_topup', 0) or 0)
        mgr.planned_picks = _planned
        mgr.pool_shortfall = _planned - _limit
        if _limit < len(mgr.draft_picks):
            del mgr.draft_picks[_limit:]
        mgr.current_pick = min(mgr.current_pick, len(mgr.draft_picks))
        return mgr


# ----------------------------------------------------------------------
# League-owned session accessors (BUG-2 fix, 2026-09-30)
#
# The FantasyDraftManager instance is created once per fantasy draft and
# lives on the league (league.fantasy_draft_manager). Views bind to it;
# destroying a view never touches it. Save/load persists a plain-dict
# journal derived from the live manager (see to_state_dict /
# from_state_dict above).
# ----------------------------------------------------------------------

def get_fantasy_draft_manager(game_manager):
    """Return the league-owned live manager, or None.

    Never creates one: creation is the binding view's job (it owns the
    player-collection side effects), and load-time rebuilds live in the
    save system.
    """
    try:
        league = getattr(game_manager, 'league', None)
        mgr = getattr(league, 'fantasy_draft_manager', None)
    except Exception:
        return None
    return mgr if isinstance(mgr, FantasyDraftManager) else None


def fantasy_session_valid(manager, league) -> bool:
    """True when the manager still belongs to this league's live objects.

    Guards against stale managers after a load that rebuilt the league
    without rebuilding the session (the save system rebuilds eagerly, so
    this is a backstop, not the primary path).
    """
    try:
        if manager is None or league is None:
            return False
        teams = getattr(manager, 'teams', None) or []
        league_teams = getattr(league, 'teams', None) or []
        if not teams or not league_teams:
            return False
        # Identity, not equality: a rebuilt league has equal-but-new teams.
        return any(t0 is t1 for t0 in teams for t1 in league_teams)
    except Exception:
        return False


def audit_fantasy_draft(manager, league) -> list:
    """Orphan/duplicate audit for a fantasy draft session.

    Every drafted prospect must be assigned to exactly one team list
    league-wide; no player may be picked twice; undrafted pool players
    must not sit on a roster. Returns a list of human-readable issue
    strings (empty = clean). Read-only: never mutates.
    """
    issues = []
    try:
        if manager is None or league is None:
            return ["no draft session to audit"]
        seen_ids = {}
        for pk in (getattr(manager, 'draft_picks', None) or []):
            player = getattr(pk, 'player', None)
            if player is None:
                continue
            try:
                pid = getattr(player, 'id', None)
            except Exception:
                pid = None
            key = pid if pid is not None else id(player)
            if key in seen_ids:
                issues.append(
                    f"duplicate pick: {getattr(player, 'full_name', '?')} "
                    f"taken at #{seen_ids[key]} and "
                    f"#{getattr(pk, 'overall_pick', '?')}")
            else:
                seen_ids[key] = getattr(pk, 'overall_pick', '?')
        # Where is every drafted player right now?
        locations = {}
        # The draft's own live player set: mid-draft this is the valid
        # home for drafted players (rosters are cleared until completion).
        in_draft_ids = set()
        try:
            for p in (getattr(manager, 'all_players', None) or []):
                try:
                    pid = getattr(p, 'id', None)
                except Exception:
                    pid = None
                in_draft_ids.add(pid if pid is not None else id(p))
        except Exception as _exc:
            debug_print("fantasy_draft.audit_fantasy_draft: suppressed", type(_exc).__name__, _exc)
        for t in (getattr(league, 'teams', None) or []):
            tname = str(getattr(t, 'team_name', '?'))
            for attr in ('roster', 'ahl_roster', 'prospects'):
                try:
                    lst = getattr(t, attr, None) or []
                except Exception:
                    lst = []
                for p in lst:
                    try:
                        pid = getattr(p, 'id', None)
                    except Exception:
                        pid = None
                    key = pid if pid is not None else id(p)
                    locations.setdefault(key, []).append(
                        f"{tname}.{attr}")
        for key, overall in seen_ids.items():
            locs = locations.get(key, [])
            # Mid-draft, drafted players live in the manager's own live
            # set (rosters are cleared for redistribution and refilled
            # only at completion) -- that is a valid home, not an orphan.
            _in_draft = key in in_draft_ids
            if not locs and not _in_draft:
                issues.append(f"orphaned prospect: pick #{overall} is on "
                              f"no team's roster")
            elif len(locs) > 1:
                issues.append(f"double-rostered prospect: pick #{overall} "
                              f"on {', '.join(locs)}")
        # Undrafted pool players must not be rostered anywhere.
        try:
            available_ids = set()
            for p in manager.get_available_players():
                try:
                    pid = getattr(p, 'id', None)
                except Exception:
                    pid = None
                available_ids.add(pid if pid is not None else id(p))
            for key in available_ids:
                if key in locations:
                    issues.append("pool player on a roster: "
                                  f"{', '.join(locations[key])}")
        except Exception as _exc:
            debug_print("fantasy_draft.audit_fantasy_draft: suppressed", type(_exc).__name__, _exc)
        # Pool shortfall/exhaustion is not an orphan, but it must
        # never be silent: the completion inbox prints audit issues,
        # so a shortened draft says so instead of claiming every
        # planned pick was filled.
        try:
            _planned = int(getattr(manager, 'planned_picks', 0) or 0)
            _made = sum(1 for pk in (getattr(manager, 'draft_picks', None)
                                     or []) if getattr(pk, 'player', None))
            if _planned and _made < _planned \
                    and manager.pool_exhausted():
                issues.append(
                    f"fantasy draft pool exhausted: {_made} of "
                    f"{_planned} planned picks filled, "
                    f"{_planned - _made} pick(s) forfeited -- the "
                    f"player pool was smaller than the draft")
            elif int(getattr(manager, 'pool_topup', 0) or 0):
                issues.append(
                    f"fantasy draft pool topped up: "
                    f"{int(manager.pool_topup)} generated filler "
                    f"player(s) added so the draft could run its "
                    f"full {_planned} picks")
            elif int(getattr(manager, 'pool_shortfall', 0) or 0):
                issues.append(
                    f"fantasy draft pool shortfall: pool is "
                    f"{int(manager.pool_shortfall)} player(s) short of "
                    f"the {_planned} planned picks -- draft shortened "
                    f"to {len(getattr(manager, 'draft_picks', None) or [])} "
                    f"picks")
        except Exception as _exc:
            debug_print("fantasy_draft.audit_fantasy_draft: suppressed", type(_exc).__name__, _exc)
    except Exception as e:
        issues.append(f"audit failed: {e}")
    return issues


# ---------------------------------------------------------------------------
# Lazy re-export of the Tk view (moved to fantasy_draft_view.py).
# PEP 562 module __getattr__: `from fantasy_draft import
# FantasyDraftView` (legacy Tk main) and attribute access keep
# working, but importing this core never imports the view -- the
# native bundle's fantasy screen only needs the manager/session/
# audit surface above. The literal import_module target keeps the
# view in the r18 bundle closure (spec allowlist), exactly as its
# code shipped inline before the split; dropping this re-export +
# the allowlist entry is the future quarantine step.
# ---------------------------------------------------------------------------
_VIEW_EXPORTS = ("FantasyDraftView", "_browser_return_nav",
                 "_browser_pick")


def __getattr__(name):
    if name in _VIEW_EXPORTS:
        import importlib
        return getattr(importlib.import_module("fantasy_draft_view"),
                       name)
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(_VIEW_EXPORTS))
