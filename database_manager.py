# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
# database_manager.py
# Database management system for Hockey Manager
# Handles player database initialization, team roster management, and player pool maintenance

import random
from typing import List, Dict, Optional
from game_classes import (Player, PlayerPosition, Team)
from player_generator import PlayerGenerator, generate_complete_database
from draft_generator import generate_draft_class

class DatabaseManager:
    """Manages the complete player database and team rosters for Hockey Manager."""
    
    def __init__(self):
        self.generator = PlayerGenerator()
        self.all_players = {}  # Dictionary of all players by ID
        self.free_agents = []
        self.prospects = []
        self.international_players = []
        self.draft_eligibles = []
        
    def initialize_database(self) -> Dict[str, List[Player]]:
        """Initialize the complete player database with all categories."""
        print("Initializing comprehensive player database...")
        
        # Generate complete database
        database = generate_complete_database()
        
        # Store references
        self.free_agents = database["free_agents"]
        self.international_players = database["international"]
        self.prospects = database["rookies"]
        
        # Create all_players dictionary
        for category, players in database.items():
            for player in players:
                self.all_players[player.id] = player
        
        print(f"Database initialized with {len(self.all_players)} total players")
        return database
    
    def populate_nhl_teams(self, teams: List[Team], nhl_players: List[Player]) -> None:
        """Populate NHL teams with realistic rosters.

        S1-1 guard: only NHL clubs, and never re-populate a club that
        already carries a real roster (>=18). The wizard path generates a
        complete world in apply_startup_settings, then setup_new_game used
        to snake-draft +20 onto every team (incl. AHL affiliates), leaving
        43-man rosters and a day-1 roster_limit_23 blocker.
        """
        teams = [t for t in (teams or [])
                 if getattr(t, "league_name", "National Hockey League")
                 == "National Hockey League"
                 and len(getattr(t, "roster", []) or []) < 18]
        if not teams:
            print("populate_nhl_teams: all NHL clubs already populated; skipping")
            return
        print("Populating NHL teams with players...")
        
        nhl_players.sort(key=lambda p: p.overall_rating(), reverse=True)
        
        # Define roster requirements per team
        # 12F/6D/2G = 20: a full dressed lineup so all 4 forward lines
        # can be filled (the lines editor builds 4 x 3F + 3 x 2D + 2G).
        roster_requirements = {
            PlayerPosition.CENTER: 4,
            PlayerPosition.LEFT_WING: 4,
            PlayerPosition.RIGHT_WING: 4,
            PlayerPosition.LEFT_DEFENSE: 3,
            PlayerPosition.RIGHT_DEFENSE: 3,
            PlayerPosition.GOALIE: 2
        }

        # Guarantee the pool can satisfy the snake draft: top up any position
        # that random generation left short (these fill 4th-line/depth roles).
        _gen = PlayerGenerator()
        for position, required_count in roster_requirements.items():
            need = required_count * len(teams)
            have = sum(1 for p in nhl_players if p.primary_position == position
                       and p.team_name == "Free Agent")
            for _ in range(max(0, need - have)):
                extra = _gen.create_player(skill_tier="NHL_DEPTH",
                                           age_category="PRIME",
                                           team_name="Free Agent",
                                           position=position)
                nhl_players.append(extra)
            if need > have:
                print(f"  topped up {need - have} {position.value}")

        # Generate NHL contracts BEFORE the draft: the draft below is
        # cap-budget-aware, so every player needs a real salary first.
        # (Players who end up in the AHL get their deals regenerated as
        # AHL_VETERAN contracts after the draft, exactly as before.)
        contract_gen = PlayerGenerator()
        for player in nhl_players:
            ovr = player.overall_rating()
            # This pool runs from 50 to about 78: a tenth stars, a quarter
            # regulars, the rest depth.
            if ovr >= 66:
                tier = "NHL_ELITE"
            elif ovr >= 60:
                tier = "NHL_STARTER"
            else:
                tier = "NHL_DEPTH"
            salary, years, two_way, ahl_salary = contract_gen.determine_contract_info(player, tier)
            player.contract.salary = salary
            # Day-one deals were signed in past summers (beta11 lane C).
            from player_generator import aged_years_remaining as _aged
            player.contract.years_remaining = _aged(years, player.age, salary)
            player.contract.two_way = two_way
            player.contract.ahl_salary = ahl_salary

        # Day-one cap situations mirror real 2026-27: each club gets a
        # payroll target (cap - seeded dead cap - real projected room).
        # The draft deals the most expensive remaining player at each
        # position to the club with the most budget left, so cap-strapped
        # contenders start stacked and tight (Vegas, Toronto, Edmonton...)
        # while cap-flush clubs start with room to weaponize (Detroit,
        # Seattle, Vancouver...). The tilt is gentle -- every club still
        # fills a full 20-man roster from across the talent curve.
        try:
            import real_cap_data as _rcd
            from salary_cap_system import DEFAULT_CAP as _CAP
        except Exception:
            _rcd = None
            _CAP = 104_000_000
        target_payroll = {}
        dead_by_team = {}
        for team in teams:
            if _rcd is not None:
                _key = _rcd._team_key(team)
                _dead = _rcd.total_dead_cap(_key)
                _room = _rcd.target_cap_room(_key)
            else:
                _dead, _room = 0, 1_000_000
            dead_by_team[team.team_name] = _dead
            target_payroll[team.team_name] = _CAP - _dead - _room
        committed = {team.team_name: 0 for team in teams}

        # Track assignments
        team_index = 0
        position_assignments = {team.team_name: {pos: 0 for pos in PlayerPosition} for team in teams}

        # First pass: budget-aware draft, per position. Each round, the
        # club with the most payroll budget remaining picks first and
        # takes the most expensive available player at that position.
        for position, required_count in roster_requirements.items():
            position_players = [p for p in nhl_players if p.primary_position == position and p.team_name == "Free Agent"]
            position_players.sort(key=lambda p: p.contract.salary, reverse=True)

            for pick_round in range(required_count):
                order = sorted(
                    teams,
                    key=lambda t: target_payroll[t.team_name] - committed[t.team_name],
                    reverse=True)
                for team in order:
                    if position_players:
                        player = position_players.pop(0)
                        player.team_name = team.team_name
                        team.add_player(player, "roster")
                        committed[team.team_name] += player.contract.salary
                        position_assignments[team.team_name][position] += 1
        
        # Second pass: Distribute remaining players
        remaining_players = [p for p in nhl_players if p.team_name == "Free Agent"]
        
        for player in remaining_players:
            # Find team with fewest players at this position
            teams_by_position_need = sorted(
                teams, 
                key=lambda t: position_assignments[t.team_name][player.primary_position]
            )
            
            target_team = teams_by_position_need[0]
            player.team_name = target_team.team_name
            
            # Determine roster level based on overall rating (100-point scale)
            overall = player.overall_rating()
            if overall >= 76:
                target_team.add_player(player, "roster")
            elif overall >= 70:
                # Some go to AHL
                if random.random() < 0.3:
                    target_team.add_player(player, "ahl")
                else:
                    target_team.add_player(player, "roster")
            else:
                target_team.add_player(player, "ahl")
            
            position_assignments[target_team.team_name][player.primary_position] += 1
            
            # If roster is getting too big, start putting players in AHL
            if len(target_team.roster) > 23:
                # Move lowest rated NHL player to AHL
                nhl_players_on_team = target_team.roster
                if nhl_players_on_team:
                    lowest_player = min(nhl_players_on_team, key=lambda p: p.overall_rating())
                    target_team.remove_player(lowest_player)
                    target_team.add_player(lowest_player, "ahl")
        
        # Add prospects to teams. PD-08 residual: this filtered on
        # team_name == "Free Agent", but rookie generation stamps a
        # junior/college team name -- so NO prospect was ever assigned
        # and every classic-path org had an empty prospects bucket
        # (part of the ~3-goalies/org depth hole). Deal the pool out
        # snake-style, goalie prospects first so every org carries a
        # goalie in the pipeline, then skaters by overall.
        _team_names = {t.team_name for t in teams}
        _pool = [p for p in self.prospects
                 if p.team_name not in _team_names]
        _goalie_prospects = sorted(
            (p for p in _pool
             if p.primary_position == PlayerPosition.GOALIE),
            key=lambda p: p.overall_rating(), reverse=True)
        _skater_prospects = sorted(
            (p for p in _pool
             if p.primary_position != PlayerPosition.GOALIE),
            key=lambda p: p.overall_rating(), reverse=True)
        for _i, _p in enumerate(_goalie_prospects):
            teams[_i % len(teams)].add_player(_p, "prospects")
        for _i, _p in enumerate(_skater_prospects):
            _round = _i // len(teams)
            _idx = _i % len(teams)
            if _round % 2:
                _idx = len(teams) - 1 - _idx
            teams[_idx].add_player(_p, "prospects")
        
        # AHL assignments get minor-league deals: regenerate them as
        # AHL_VETERAN contracts (they held placeholder NHL deals from the
        # pre-draft pass above). NHL-roster deals are already set.
        contract_gen = PlayerGenerator()
        for team in teams:
            for player in list(team.ahl_roster):
                salary, years, two_way, ahl_salary = contract_gen.determine_contract_info(player, "AHL_VETERAN")
                player.contract.salary = salary
                from player_generator import aged_years_remaining as _aged
                player.contract.years_remaining = _aged(years, player.age, salary)
                player.contract.two_way = two_way
                player.contract.ahl_salary = ahl_salary

        # Cap compliance safety net: the budget-aware draft aims each club
        # at its real 2026-27 situation, but randomness can still leave a
        # club over the cap -- no team may start in violation. Scale deals
        # proportionally so payroll + that club's seeded dead cap fits
        # under the cap with a $500K cushion. Relative pay structure is
        # preserved: stars still earn the most, depth still earns the least.
        salary_cap = _CAP
        for team in teams:
            dead = dead_by_team.get(team.team_name, 0)
            target = salary_cap - dead - 500_000
            roster = list(team.roster)
            # Iterate: the $775k league-minimum floor can nudge payroll back
            # over target, so rescale the non-floored deals until it fits.
            for _ in range(10):
                payroll = sum(p.contract.salary for p in roster)
                if payroll <= target or target <= 0:
                    break
                scale = target / payroll
                for player in roster:
                    player.contract.salary = max(
                        775_000,
                        int(player.contract.salary * scale // 25000 * 25000))

        # Lane E UX gate (fresh-career floor softlock): the draft aims
        # each club at target_payroll, but generated contract bands
        # (post rating-deflation) sum to only ~$24-36M -- every club
        # started $42M+ under the $78M salary floor, so the user's
        # first Continue was blocked by a floor no reasonable signing
        # spree could reach. Mirror the scale-down safety net upward:
        # scale non-ELC deals proportionally to the club's designed
        # target payroll (relative pay structure preserved, individual
        # cap 20% of ceiling, ELC deals untouched).
        for team in teams:
            roster = list(team.roster)
            goal = int(target_payroll.get(team.team_name, 0) or 0)
            if goal <= 0 or not roster:
                continue
            for _ in range(10):
                payroll = sum(p.contract.salary for p in roster)
                if payroll >= goal * 0.99:
                    break
                scalable = [p for p in roster
                            if p.contract.salary > 1_025_000]
                fixed = payroll - sum(p.contract.salary
                                      for p in scalable)
                room = goal - fixed
                base = sum(p.contract.salary for p in scalable)
                if not scalable or base <= 0 or room <= base:
                    break
                scale = room / base
                for player in scalable:
                    player.contract.salary = min(
                        20_500_000,
                        int(player.contract.salary * scale
                            // 25000 * 25000))

        print("NHL teams populated successfully")
        # Post-pass: guarantee 2 NHL goalies per team. The roster-size trim
        # above can demote a team's 2nd goalie to the AHL, which triggers
        # a day-one dress_minimum blocker. Recall from AHL if needed.
        # BUG FIX (2026-10-07): if the team has ZERO goalies in both NHL
        # and AHL (random generation can do this), GENERATE new ones --
        # the old code just gave up (break) leaving the team goalie-less.
        _gen = PlayerGenerator()
        for team in teams:
            def _is_g(p):
                return str(getattr(getattr(p, 'primary_position', None), 'value', '')) == 'G'
            nhl_goalies = [p for p in (team.roster or []) if _is_g(p)]
            while len(nhl_goalies) < 2:
                ahl_goalies = [p for p in (getattr(team, 'ahl_roster', []) or []) if _is_g(p)]
                if ahl_goalies:
                    # Recall the best AHL goalie
                    best = max(ahl_goalies, key=lambda p: p.overall_rating())
                    team.ahl_roster.remove(best)
                    team.roster.append(best)
                    nhl_goalies.append(best)
                else:
                    # No goalies anywhere: generate a new one
                    try:
                        new_g = _gen.create_player(
                            skill_tier="NHL_DEPTH",
                            age_category="PRIME",
                            position=PlayerPosition.GOALIE,
                            team_name=getattr(team, 'team_name', ''))
                        team.roster.append(new_g)
                        nhl_goalies.append(new_g)
                    except Exception:
                        break  # generator failed; avoid infinite loop
                # Stay at 23: demote lowest-rated skater to make room
                if len(team.roster) > 23:
                    skaters = [p for p in team.roster if not _is_g(p)]
                    if skaters:
                        worst = min(skaters, key=lambda p: p.overall_rating())
                        team.roster.remove(worst)
                        if not hasattr(team, 'ahl_roster') or team.ahl_roster is None:
                            team.ahl_roster = []
                        team.ahl_roster.append(worst)
        # Goalie depth guarantee (PD-08 residual): classic orgs carried
        # ~3 goalies total (2 NHL + ~1 other, nobody in the AHL), so
        # one injury meant dressing a skater. A real org carries 5-6
        # under contract (2 NHL, 2 AHL, 1-2 pipeline). Top every org
        # up to 5 with AHL-tier goalies on minor-league deals.
        for team in teams:
            def _org_goalies(t=team):
                return [p for b in ("roster", "ahl_roster", "prospects")
                        for p in (getattr(t, b, []) or []) if _is_g(p)]
            _guard = 0
            while len(_org_goalies()) < 5 and _guard < 5:
                _guard += 1
                try:
                    _depth_g = _gen.create_player(
                        skill_tier="AHL_VETERAN",
                        age_category=random.choice(["YOUNG", "PRIME"]),
                        position=PlayerPosition.GOALIE,
                        team_name=team.team_name)
                except Exception:
                    break
                team.add_player(_depth_g, "ahl")
                self.all_players[_depth_g.id] = _depth_g
        # Farm slate guarantee (PD-08 AHL slate, lane6): the classic
        # pool is 800 NHL players for 32 orgs, so after the 20-man
        # NHL draft each farm held only the leftovers (measured
        # min 3 / mean 6.4 / max 8, 0/32 dressable). Top every farm
        # up to a dressable 12F/6D/2G slate with AHL-tier players
        # on minor-league deals at the missing positions -- the
        # same slate the comprehensive generator deals.
        _slate = {PlayerPosition.CENTER: 4,
                  PlayerPosition.LEFT_WING: 4,
                  PlayerPosition.RIGHT_WING: 4,
                  PlayerPosition.LEFT_DEFENSE: 3,
                  PlayerPosition.RIGHT_DEFENSE: 3,
                  PlayerPosition.GOALIE: 2}
        for team in teams:
            for _pos, _want in _slate.items():
                _have = sum(
                    1 for p in (getattr(team, "ahl_roster", []) or [])
                    if p.primary_position == _pos)
                for _ in range(max(0, _want - _have)):
                    try:
                        _depth = _gen.create_player(
                            skill_tier=random.choice(
                                ["AHL_VETERAN", "AHL_VETERAN",
                                 "AHL_PROSPECT"]),
                            age_category=random.choice(
                                ["YOUNG", "PRIME", "PRIME"]),
                            position=_pos,
                            team_name=team.team_name)
                    except Exception:
                        break
                    _sal, _yrs, _tw, _ahl_sal = \
                        contract_gen.determine_contract_info(
                            _depth, "AHL_VETERAN")
                    _depth.contract.salary = _sal
                    from player_generator import \
                        aged_years_remaining as _aged2
                    _depth.contract.years_remaining = _aged2(
                        _yrs, _depth.age, _sal)
                    _depth.contract.two_way = _tw
                    _depth.contract.ahl_salary = _ahl_sal
                    team.add_player(_depth, "ahl")
                    self.all_players[_depth.id] = _depth
        self._print_roster_summary(teams)
    
    def populate_ahl_teams(self, ahl_teams: List[Team]) -> None:
        """Populate AHL teams with appropriate players."""
        print("Populating AHL teams...")
        
        # Generate AHL-specific players
        ahl_players = []
        for _ in range(len(ahl_teams) * 20):  # 20 players per AHL team
            player = self.generator.create_player(
                skill_tier=random.choice(["AHL_VETERAN", "AHL_PROSPECT"]),
                age_category=random.choice(["YOUNG", "PRIME", "VETERAN"])
            )
            ahl_players.append(player)
            self.all_players[player.id] = player
        
        # Distribute players among AHL teams
        team_index = 0
        for player in ahl_players:
            team = ahl_teams[team_index % len(ahl_teams)]
            player.team_name = team.team_name
            team.add_player(player, "roster")
            team_index += 1
        
        print(f"Populated {len(ahl_teams)} AHL teams")
    
    def generate_draft_class(self, year: int, size: int = 336, quality: str = "Normal") -> List[Player]:
        """Generate a new draft class for the specified year."""
        print(f"Generating {year} draft class (quality: {quality})...")
        
        draft_class = generate_draft_class(
            size, quality=quality, draft_year=year)
        
        # Add to database
        for player in draft_class:
            self.all_players[player.id] = player
        
        self.draft_eligibles = draft_class
        return draft_class
    
    def create_free_agent_market(self, player_count: int = 100) -> List[Player]:
        """Create a robust free agent market."""
        print(f"Creating free agent market with {player_count} players...")
        
        free_agents = []
        
        # Mix of skill levels for free agents
        skill_distributions = {
            "NHL_DEPTH": 0.30,
            "AHL_VETERAN": 0.40,
            "INTERNATIONAL": 0.20,
            "JUNIOR_ELITE": 0.10
        }
        
        age_distributions = {
            "YOUNG": 0.20,
            "PRIME": 0.30,
            "VETERAN": 0.35,
            "OLDTIMER": 0.15
        }
        
        for _ in range(player_count):
            skill_tier = random.choices(
                list(skill_distributions.keys()),
                weights=list(skill_distributions.values()),
                k=1
            )[0]
            
            age_category = random.choices(
                list(age_distributions.keys()),
                weights=list(age_distributions.values()),
                k=1
            )[0]
            
            player = self.generator.create_player(
                skill_tier=skill_tier,
                age_category=age_category,
                team_name="Free Agent"
            )
            
            free_agents.append(player)
            self.all_players[player.id] = player
        
        self.free_agents.extend(free_agents)
        return free_agents
    
    def add_international_discovery_pool(self, size: int = 200) -> List[Player]:
        """Add international players that can be discovered through scouting."""
        print(f"Adding {size} international players to discovery pool...")
        
        international_players = self.generator.generate_international_players(size)
        
        for player in international_players:
            self.all_players[player.id] = player
        
        self.international_players.extend(international_players)
        return international_players
    
    def get_players_by_criteria(self, 
                               position: Optional[PlayerPosition] = None,
                               min_age: Optional[int] = None,
                               max_age: Optional[int] = None,
                               min_overall: Optional[int] = None,
                               max_overall: Optional[int] = None,
                               team_name: Optional[str] = None,
                               nationality: Optional[str] = None) -> List[Player]:
        """Get players matching specific criteria."""
        matching_players = []
        
        for player in self.all_players.values():
            # Position filter
            if position and player.primary_position != position:
                continue
            
            # Age filters
            if min_age and player.age < min_age:
                continue
            if max_age and player.age > max_age:
                continue
            
            # Overall rating filters
            if min_overall and player.overall_rating() < min_overall:
                continue
            if max_overall and player.overall_rating() > max_overall:
                continue
            
            # Team filter
            if team_name and player.team_name != team_name:
                continue
            
            # Nationality filter
            if nationality and getattr(player, 'nationality', '') != nationality:
                continue
            
            matching_players.append(player)
        
        return matching_players
    
    def get_free_agents(self) -> List[Player]:
        """Get all free agent players."""
        return [p for p in self.all_players.values() if p.team_name == "Free Agent"]
    
    def get_prospects(self) -> List[Player]:
        """Get all prospect players."""
        return self.prospects
    
    def get_international_players(self) -> List[Player]:
        """Get all international players."""
        return self.international_players
    
    def simulate_offseason_movement(self, teams: List[Team]) -> None:
        """Simulate some offseason player movement to create realistic turnover."""
        print("Simulating offseason player movement...")
        
        # Some players become free agents
        from game_classes import is_human_managed
        for team in teams:
            if is_human_managed(team):
                continue  # a person decides who leaves
            # 2-5 players per team might leave
            departing_count = random.randint(2, 5)
            
            # Prefer older, lower-rated players to leave
            candidates = []
            for player_list in [team.roster, team.ahl_roster]:
                candidates.extend(player_list)
            
            if candidates:
                # Sort by combination of age and reverse overall rating
                candidates.sort(key=lambda p: (p.age * 2) - p.overall_rating(), reverse=True)
                
                for i in range(min(departing_count, len(candidates))):
                    player = candidates[i]
                    team.remove_player(player)
                    player.team_name = "Free Agent"
                    if player not in self.free_agents:
                        self.free_agents.append(player)
        
        print("Offseason movement simulation complete")
    
    def _print_roster_summary(self, teams: List[Team]) -> None:
        """Log a one-line summary of team rosters."""
        total = sum(len(t.roster) + len(t.ahl_roster) for t in teams)
        print(f"Rosters populated: {len(teams)} teams, {total} players")
    
    def optimize_performance(self) -> Dict[str, any]:
        """Phase-2 maintenance hook (monthly). GameManager.db_manager
        aliases this class, but the method only existed on
        database_indexing.DatabaseManager -- every monthly call
        AttributeError'd into the non-fatal print. Prune all_players
        entries that are no longer reachable is unsafe without a
        league ref, so this is a bounded GC + stats report."""
        import gc
        collected = gc.collect()
        return {"collected": collected,
                "all_players": len(self.all_players),
                "free_agents": len(self.free_agents)}

    def get_performance_report(self) -> str:
        return (f"DatabaseManager: {len(self.all_players)} players, "
                f"{len(self.free_agents)} free agents, "
                f"{len(self.draft_eligibles)} draft eligibles")

    def get_database_statistics(self) -> Dict[str, any]:
        """Get comprehensive database statistics."""
        stats = {
            "total_players": len(self.all_players),
            "free_agents": len(self.get_free_agents()),
            "prospects": len(self.prospects),
            "international": len(self.international_players),
            "position_distribution": {},
            "age_distribution": {},
            "nationality_distribution": {},
            "overall_distribution": {}
        }
        
        # Calculate distributions
        all_players_list = list(self.all_players.values())
        
        # Position distribution
        for position in PlayerPosition:
            count = len([p for p in all_players_list if p.primary_position == position])
            stats["position_distribution"][position.name] = count
        
        # Age distribution
        for age_range in ["18-22", "23-27", "28-32", "33-37", "38+"]:
            if age_range == "18-22":
                count = len([p for p in all_players_list if 18 <= p.age <= 22])
            elif age_range == "23-27":
                count = len([p for p in all_players_list if 23 <= p.age <= 27])
            elif age_range == "28-32":
                count = len([p for p in all_players_list if 28 <= p.age <= 32])
            elif age_range == "33-37":
                count = len([p for p in all_players_list if 33 <= p.age <= 37])
            else:  # 38+
                count = len([p for p in all_players_list if p.age >= 38])
            
            stats["age_distribution"][age_range] = count
        
        # Overall rating distribution (100-point scale)
        for rating_range in ["60-69", "70-79", "80-84", "85-89", "90+"]:
            lo, hi = {"60-69": (60, 69), "70-79": (70, 79), "80-84": (80, 84),
                      "85-89": (85, 89), "90+": (90, 99)}[rating_range]
            count = len([p for p in all_players_list if lo <= p.overall_rating() <= hi])
            stats["overall_distribution"][rating_range] = count

        return stats

def _nhl_teams_populated(teams) -> bool:
    """True when the NHL clubs already carry generated rosters."""
    nhl = [t for t in (teams or [])
           if getattr(t, "league_name", "National Hockey League")
           == "National Hockey League"]
    return bool(nhl) and all(
        len(getattr(t, "roster", []) or []) >= 18 for t in nhl)


def attach_existing_league(league) -> DatabaseManager:
    """DatabaseManager view over an already-generated league (S1-1).

    No population, no new draft class: indexes the players the generator
    already placed and preserves league.draft_prospects / free agents.
    """
    db = DatabaseManager()
    teams = list(getattr(league, "teams", []) or [])
    pools = []
    for t in teams:
        pools += list(getattr(t, "roster", []) or [])
        pools += list(getattr(t, "ahl_roster", []) or [])
        pools += list(getattr(t, "prospects", []) or [])
    db.free_agents = list(getattr(league, "free_agents", []) or [])
    db.draft_eligibles = list(getattr(league, "draft_prospects", []) or [])
    pools += db.free_agents + db.draft_eligibles
    for pl in pools:
        pid = getattr(pl, "id", None)
        if pid is not None:
            db.all_players[pid] = pl
    db.prospects = [pl for t in teams
                    for pl in (getattr(t, "prospects", []) or [])]
    return db


# Convenience function for main game integration
def initialize_game_database(teams: List[Team], league=None) -> DatabaseManager:
    """Initialize the complete game database with all players and populate teams.

    Split init from population (S1-1): when the league is already
    generated/populated (wizard path), attach to it instead of
    re-populating rosters and clobbering draft prospects.
    """
    if league is not None and _nhl_teams_populated(
            getattr(league, "teams", teams)):
        print("initialize_game_database: league already populated; attaching")
        return attach_existing_league(league)
    if _nhl_teams_populated(teams):
        print("initialize_game_database: teams already populated; attaching")
        class _Shim:  # minimal league-shaped view over bare teams
            pass
        shim = _Shim(); shim.teams = teams
        shim.free_agents = []; shim.draft_prospects = []
        return attach_existing_league(shim)
    print("Initializing game database...")

    db_manager = DatabaseManager()
    
    # Initialize player database
    database = db_manager.initialize_database()
    
    # Populate NHL teams
    db_manager.populate_nhl_teams(teams, database["nhl_players"])
    
    # Create additional free agents
    db_manager.create_free_agent_market(150)
    
    # Add international discovery pool
    db_manager.add_international_discovery_pool(300)
    
    # Generate current year draft class
    current_year = int(getattr(league, "season_year", 0) or 2026) + 1
    db_manager.generate_draft_class(current_year)
    
    # Print final statistics
    stats = db_manager.get_database_statistics()
    print(f"\nDatabase initialization complete!")
    print(f"Total players: {stats['total_players']}")
    print(f"Free agents: {stats['free_agents']}")
    print(f"International players: {stats['international']}")
    print(f"Draft eligibles: {len(db_manager.draft_eligibles)}")
    
    return db_manager

# Example usage
if __name__ == "__main__":
    # Test database initialization
    from game_classes import Team
    
    # Create some test teams
    test_teams = [
        Team("Test Team 1"),
        Team("Test Team 2"),
        Team("Test Team 3")
    ]
    
    # Initialize database
    db_manager = initialize_game_database(test_teams)
    
    # Print statistics
    stats = db_manager.get_database_statistics()
    print("\nFinal Database Statistics:")
    for category, data in stats.items():
        if isinstance(data, dict):
            print(f"\n{category.replace('_', ' ').title()}:")
            for key, value in data.items():
                print(f"  {key}: {value}")
        else:
            print(f"{category.replace('_', ' ').title()}: {data}")
