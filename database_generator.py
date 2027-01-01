# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
# database_generator.py
# Comprehensive database generation system inspired by Eastside Hockey Manager
# Supports multiple database sizes for different levels of realism and detail

import random
from typing import (List, Dict, Optional)
from game_classes import (Player, Team, League, PlayerPosition, Contract, debug_print,
                                StaffRole, STAFF_ROLE_BASE_SALARY,
                                staff_salary_for, ensure_gm_outrates_agm,
                                clamp_staff_experience)
from dataclasses import dataclass
import mesh_system

# ---------------------------------------------------------------------------
# R5 (UI repairs, expanded): staff role design.
#
# HIREABLE_STAFF_ROLES -- roles with real game value (coaches, scouts,
# analytics). These appear in the free-agent staff pool with real depth so
# hiring is actually possible.
#
# BACKGROUND_STAFF_ROLES -- physio-type support roles. They are auto-filled
# on every club (no hiring needed) and never appear in the FA pool or the
# Hire Staff flow. Their ratings still matter where read (e.g. medical
# staff feed the injury-recovery modifier in injury_data).
# ---------------------------------------------------------------------------
HIREABLE_STAFF_ROLES = (
    StaffRole.GENERAL_MANAGER,
    StaffRole.ASSISTANT_GENERAL_MANAGER,
    StaffRole.HEAD_COACH,
    StaffRole.ASSOCIATE_COACH,
    StaffRole.ASSISTANT_COACH,
    StaffRole.GOALIE_COACH,
    StaffRole.POWER_PLAY_COACH,
    StaffRole.PENALTY_KILL_COACH,
    StaffRole.VIDEO_COACH,
    StaffRole.SKILLS_COACH,
    StaffRole.SKATING_COACH,
    StaffRole.CONDITIONING_COACH,
    StaffRole.STRENGTH_COACH,
    StaffRole.HEAD_SCOUT,
    StaffRole.PROFESSIONAL_SCOUT,
    StaffRole.AMATEUR_SCOUT,
    StaffRole.EUROPEAN_SCOUT,
    StaffRole.ADVANCE_SCOUT,
    StaffRole.ANALYTICS_DIRECTOR,
)

BACKGROUND_STAFF_ROLES = (
    StaffRole.TEAM_DOCTOR,
    StaffRole.PHYSIOTHERAPIST,
    StaffRole.EQUIPMENT_MANAGER,
    StaffRole.STATISTICIAN,
    StaffRole.MEDIA_RELATIONS,
)

# R5 (UI repairs, expanded): full hockey-ops org template.
# Each entry is (role, count, base salary). Shared by new-game
# generation and the old-save backfill so they never drift.
TEAM_STAFF_TEMPLATE = [
    # Management
    (StaffRole.GENERAL_MANAGER, 1, STAFF_ROLE_BASE_SALARY[StaffRole.GENERAL_MANAGER]),
    (StaffRole.ASSISTANT_GENERAL_MANAGER, 1, STAFF_ROLE_BASE_SALARY[StaffRole.ASSISTANT_GENERAL_MANAGER]),
    # Coaching staff
    (StaffRole.HEAD_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.HEAD_COACH]),
    (StaffRole.ASSOCIATE_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.ASSOCIATE_COACH]),
    (StaffRole.ASSISTANT_COACH, 2, STAFF_ROLE_BASE_SALARY[StaffRole.ASSISTANT_COACH]),
    (StaffRole.GOALIE_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.GOALIE_COACH]),
    (StaffRole.POWER_PLAY_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.POWER_PLAY_COACH]),
    (StaffRole.PENALTY_KILL_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.PENALTY_KILL_COACH]),
    (StaffRole.VIDEO_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.VIDEO_COACH]),
    # Development staff
    (StaffRole.SKILLS_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.SKILLS_COACH]),
    (StaffRole.SKATING_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.SKATING_COACH]),
    (StaffRole.CONDITIONING_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.CONDITIONING_COACH]),
    (StaffRole.STRENGTH_COACH, 1, STAFF_ROLE_BASE_SALARY[StaffRole.STRENGTH_COACH]),
    # Scouting staff
    (StaffRole.HEAD_SCOUT, 1, STAFF_ROLE_BASE_SALARY[StaffRole.HEAD_SCOUT]),
    (StaffRole.PROFESSIONAL_SCOUT, 2, STAFF_ROLE_BASE_SALARY[StaffRole.PROFESSIONAL_SCOUT]),
    (StaffRole.AMATEUR_SCOUT, 2, STAFF_ROLE_BASE_SALARY[StaffRole.AMATEUR_SCOUT]),
    (StaffRole.EUROPEAN_SCOUT, 1, STAFF_ROLE_BASE_SALARY[StaffRole.EUROPEAN_SCOUT]),
    (StaffRole.ADVANCE_SCOUT, 1, STAFF_ROLE_BASE_SALARY[StaffRole.ADVANCE_SCOUT]),
    # Analytics
    (StaffRole.ANALYTICS_DIRECTOR, 1, STAFF_ROLE_BASE_SALARY[StaffRole.ANALYTICS_DIRECTOR]),
    # Medical & support (background: auto-filled, never hireable)
    (StaffRole.TEAM_DOCTOR, 1, STAFF_ROLE_BASE_SALARY[StaffRole.TEAM_DOCTOR]),
    (StaffRole.PHYSIOTHERAPIST, 1, STAFF_ROLE_BASE_SALARY[StaffRole.PHYSIOTHERAPIST]),
    (StaffRole.EQUIPMENT_MANAGER, 1, STAFF_ROLE_BASE_SALARY[StaffRole.EQUIPMENT_MANAGER]),
    # Analytics & media (background: auto-filled, never hireable)
    (StaffRole.STATISTICIAN, 1, STAFF_ROLE_BASE_SALARY[StaffRole.STATISTICIAN]),
    (StaffRole.MEDIA_RELATIONS, 1, STAFF_ROLE_BASE_SALARY[StaffRole.MEDIA_RELATIONS]),
]

@dataclass
class DatabaseConfig:
    """Configuration for database generation"""
    name: str
    description: str
    total_players: int
    prospects_per_draft: int
    leagues_count: int
    teams_per_league: int
    depth_factor: float  # Multiplier for roster depth
    veteran_distribution: float  # Percentage of veteran players
    international_factor: float  # International player diversity
    minor_league_depth: int  # Number of minor league levels
    staff_count: int  # Support staff per team
    league_infos: Optional[List[dict]] = None  # Custom league list; if set, overrides LEAGUE_STRUCTURES lookup

# Database size configurations inspired by EHM
DATABASE_CONFIGURATIONS = {
    "Default": DatabaseConfig(
        name="Default Database",
        description="Puck Dynasty tuned standard: 84-game NHL+AHL world with full prospect depth (336/draft) and deep staff pool. Recommended.",
        total_players=8000,
        prospects_per_draft=336,
        leagues_count=2,
        teams_per_league=32,
        depth_factor=1.0,
        veteran_distribution=0.7,
        international_factor=1.0,
        minor_league_depth=2,
        staff_count=28
    ),
    "Small": DatabaseConfig(
        name="Small Database",
        description="Quick start with essential players only. Perfect for faster gameplay and learning.",
        total_players=8000,
        prospects_per_draft=150,
        leagues_count=2,
        teams_per_league=30,
        depth_factor=0.7,
        veteran_distribution=0.6,
        international_factor=0.8,
        minor_league_depth=2,
        staff_count=8
    ),
    "Medium": DatabaseConfig(
        name="Medium Database",
        description="Balanced database with good depth and variety. Recommended for most players.",
        total_players=25000,
        prospects_per_draft=224,
        leagues_count=5,
        teams_per_league=28,
        depth_factor=1.0,
        veteran_distribution=0.7,
        international_factor=1.0,
        minor_league_depth=3,
        staff_count=15
    ),
    "Large": DatabaseConfig(
        name="Large Database",
        description="Extensive database with detailed minor leagues and international depth.",
        total_players=50000,
        prospects_per_draft=300,
        leagues_count=12,
        teams_per_league=25,
        depth_factor=1.3,
        veteran_distribution=0.75,
        international_factor=1.2,
        minor_league_depth=4,
        staff_count=20
    ),
    "Massive": DatabaseConfig(
        name="Massive Database",
        description="Ultimate realism with comprehensive global hockey representation. For dedicated managers.",
        total_players=100000,
        prospects_per_draft=450,
        leagues_count=25,
        teams_per_league=24,
        depth_factor=1.5,
        veteran_distribution=0.8,
        international_factor=1.5,
        minor_league_depth=6,
        staff_count=30
    )
}

# Real NHL team names for authentic experience (2024-25 season)
NHL_TEAMS = [
    "Boston Bruins", "Buffalo Sabres", "Detroit Red Wings", "Florida Panthers",
    "Montreal Canadiens", "Ottawa Senators", "Tampa Bay Lightning", "Toronto Maple Leafs",
    "Carolina Hurricanes", "Columbus Blue Jackets", "New Jersey Devils", "NY Islanders",
    "NY Rangers", "Philadelphia Flyers", "Pittsburgh Penguins", "Washington Capitals",
    "Utah Hockey Club", "Chicago Blackhawks", "Colorado Avalanche", "Dallas Stars",
    "Minnesota Wild", "Nashville Predators", "St. Louis Blues", "Winnipeg Jets",
    "Anaheim Ducks", "Calgary Flames", "Edmonton Oilers", "Los Angeles Kings",
    "San Jose Sharks", "Seattle Kraken", "Vancouver Canucks", "Vegas Golden Knights"
]

# NHL Team divisions and conferences (2024-25 season)
NHL_TEAM_INFO = {
    # Atlantic Division (Eastern Conference)
    "Boston Bruins": {"division": "Atlantic", "conference": "Eastern"},
    "Buffalo Sabres": {"division": "Atlantic", "conference": "Eastern"},
    "Detroit Red Wings": {"division": "Atlantic", "conference": "Eastern"},
    "Florida Panthers": {"division": "Atlantic", "conference": "Eastern"},
    "Montreal Canadiens": {"division": "Atlantic", "conference": "Eastern"},
    "Ottawa Senators": {"division": "Atlantic", "conference": "Eastern"},
    "Tampa Bay Lightning": {"division": "Atlantic", "conference": "Eastern"},
    "Toronto Maple Leafs": {"division": "Atlantic", "conference": "Eastern"},
    
    # Metropolitan Division (Eastern Conference)
    "Carolina Hurricanes": {"division": "Metropolitan", "conference": "Eastern"},
    "Columbus Blue Jackets": {"division": "Metropolitan", "conference": "Eastern"},
    "New Jersey Devils": {"division": "Metropolitan", "conference": "Eastern"},
    "NY Islanders": {"division": "Metropolitan", "conference": "Eastern"},
    "NY Rangers": {"division": "Metropolitan", "conference": "Eastern"},
    "Philadelphia Flyers": {"division": "Metropolitan", "conference": "Eastern"},
    "Pittsburgh Penguins": {"division": "Metropolitan", "conference": "Eastern"},
    "Washington Capitals": {"division": "Metropolitan", "conference": "Eastern"},
    
    # Central Division (Western Conference)
    "Chicago Blackhawks": {"division": "Central", "conference": "Western"},
    "Colorado Avalanche": {"division": "Central", "conference": "Western"},
    "Dallas Stars": {"division": "Central", "conference": "Western"},
    "Minnesota Wild": {"division": "Central", "conference": "Western"},
    "Nashville Predators": {"division": "Central", "conference": "Western"},
    "St. Louis Blues": {"division": "Central", "conference": "Western"},
    "Utah Hockey Club": {"division": "Central", "conference": "Western"},
    "Winnipeg Jets": {"division": "Central", "conference": "Western"},
    
    # Pacific Division (Western Conference)
    "Anaheim Ducks": {"division": "Pacific", "conference": "Western"},
    "Calgary Flames": {"division": "Pacific", "conference": "Western"},
    "Edmonton Oilers": {"division": "Pacific", "conference": "Western"},
    "Los Angeles Kings": {"division": "Pacific", "conference": "Western"},
    "San Jose Sharks": {"division": "Pacific", "conference": "Western"},
    "Seattle Kraken": {"division": "Pacific", "conference": "Western"},
    "Vancouver Canucks": {"division": "Pacific", "conference": "Western"},
    "Vegas Golden Knights": {"division": "Pacific", "conference": "Western"}
}

# AHL team names for realism
AHL_TEAMS = [
    "Providence Bruins", "Rochester Americans", "Grand Rapids Griffins", "Charlotte Checkers",
    "Laval Rocket", "Belleville Senators", "Syracuse Crunch", "Toronto Marlies",
    "Chicago Wolves", "Cleveland Monsters", "Utica Comets", "Bridgeport Islanders",
    "Hartford Wolf Pack", "Lehigh Valley Phantoms", "Wilkes-Barre/Scranton Penguins", "Hershey Bears",
    "Tucson Roadrunners", "Rockford IceHogs", "Colorado Eagles", "Texas Stars",
    "Iowa Wild", "Milwaukee Admirals", "Springfield Thunderbirds", "Manitoba Moose",
    "San Diego Gulls", "Calgary Wranglers", "Bakersfield Condors", "Ontario Reign",
    "San Jose Barracuda", "Coachella Valley Firebirds", "Abbotsford Canucks", "Henderson Silver Knights"
]
# Fictional name pools (beta11 lane C): common given names and generic
# surnames of each country plus invented compounds -- no recognizable
# NHL-player surnames (name_safety blocklist remains as backstop).
EXTENDED_FIRST_NAMES = {
    'Canada': ['Aiden', 'Liam', 'Noah', 'Logan', 'Ethan', 'Jacob', 'Nathan', 'Connor', 'William', 
        'Jack', 'Owen', 'Ryan', 'Shane', 'Cole', 'Mason', 'Lucas', 'Isaac', 'Dylan', 'Carter', 
        'Hunter', 'Tyler', 'Cameron', 'Brendan', 'Colton', 'Garrett', 'Austin', 'Blake', 'Brett', 
        'Braden', 'Cody', 'Devon', 'Dawson', 'Griffin', 'Jesse', 'Jared', 'Kyle', 'Quinn', 'Reed', 
        'Tanner', 'Zach', 'Brayden', 'Nolan', 'Gavin', 'Adam', 'Sean', 'Eric', 'Marc', 'Luc', 
        'Pierre', 'Andre', 'Simon', 'Felix', 'Olivier', 'Hugo', 'Theo', 'Emile', 'Antoine', 
        'Cedric', 'Maxime', 'Samuel', 'Gabriel', 'Raphael', 'Thomas', 'Nicolas', 'Vincent', 
        'Alexis'],
    'USA': ['Jackson', 'Wyatt', 'Carter', 'Luke', 'Brady', 'Blake', 'Hunter', 'Zach', 'Tyler', 
        'Brock', 'Chase', 'Austin', 'Cody', 'Seth', 'Trevor', 'Jake', 'Jeremy', 'Cam', 'Mason', 
        'Ethan', 'Connor', 'Ryan', 'Cole', 'Alex', 'Drew', 'Garrett', 'Logan', 'Parker', 'Spencer', 
        'Trent', 'Wade', 'Mitchell', 'Kevin', 'Shane', 'Derek', 'Brandon', 'Dustin', 'Craig', 
        'Jared', 'Kyle', 'Nolan', 'Gavin', 'Owen', 'Caleb', 'Henry', 'Isaac', 'Jonas', 'Grant', 
        'Felix', 'Miles', 'Reid', 'Bennett', 'Brooks', 'Hudson', 'Landon', 'Everett', 'Asher', 
        'Silas', 'Jude', 'Micah', 'Tobias', 'Jonah', 'Elias', 'Amos'],
    'Sweden': ['Erik', 'Oscar', 'Elias', 'Anton', 'Oliver', 'William', 'Filip', 'Gustav', 'Victor', 
        'Emil', 'Rasmus', 'Lucas', 'Nils', 'Simon', 'Marcus', 'Joel', 'Adam', 'Jakob', 'Linus', 
        'Hampus', 'Isak', 'Axel', 'Hugo', 'Noah', 'Leo', 'Theo', 'Alexander', 'Felix', 'Wilmer', 
        'Benjamin', 'Ludvig', 'Max', 'Charlie', 'Vincent', 'Viggo', 'Gabriel', 'Melvin', 'Melker', 
        'Albin', 'Arvid', 'Dante', 'Casper', 'Elis', 'Vide', 'Milton', 'Love', 'Noel', 'Ebbe', 
        'Frans', 'Otto', 'Tage'],
    'Finland': ['Mikko', 'Kaapo', 'Patrik', 'Joonas', 'Lauri', 'Aleksi', 'Ville', 'Juuso', 'Eero', 
        'Eetu', 'Valtteri', 'Miro', 'Juha', 'Janne', 'Teuvo', 'Sami', 'Jari', 'Artturi', 'Jesse', 
        'Kasperi', 'Roope', 'Aatu', 'Joel', 'Rasmus', 'Niko', 'Santtu', 'Veeti', 'Joona', 'Topias', 
        'Otto', 'Onni', 'Leevi', 'Aku', 'Niilo', 'Eemil', 'Aleksis', 'Nooa', 'Riku', 'Kasper', 
        'Elmeri', 'Olli', 'Antti', 'Topi', 'Niklas', 'Saku', 'Jesperi', 'Arttu', 'Peetu', 'Konsta', 
        'Eeli'],
    'Russia': ['Andrei', 'Sergei', 'Vladimir', 'Alexander', 'Ivan', 'Dmitri', 'Mikhail', 'Nikita', 
        'Evgeni', 'Pavel', 'Maxim', 'Yuri', 'Igor', 'Kirill', 'Fyodor', 'Ilya', 'Artem', 'Vasili', 
        'Denis', 'Alexei', 'Viktor', 'Oleg', 'Roman', 'Anatoli', 'Boris', 'Leonid', 'Valentin', 
        'Grigory', 'Stanislav', 'Ruslan', 'Vladislav', 'Anton', 'Konstantin', 'Georgi', 'Nikolai', 
        'Pyotr', 'Stepan', 'Timur', 'Yegor', 'Zakhar', 'Matvei', 'Daniil', 'Bogdan', 'Arseny', 
        'Gleb', 'Savva', 'Timofei'],
    'Czech': ['Jakub', 'Jan', 'Tomas', 'David', 'Pavel', 'Martin', 'Filip', 'Petr', 'Jiri', 
        'Dominik', 'Radek', 'Marek', 'Michal', 'Lukas', 'Josef', 'Roman', 'Ondrej', 'Daniel', 
        'Karel', 'Miroslav', 'Vojtech', 'Adam', 'Matej', 'Stepan', 'Vaclav', 'Patrik', 'Ales', 
        'Milan', 'Zdenek', 'Libor', 'Stanislav', 'Jaroslav', 'Miloslav', 'Vladimir', 'Frantisek', 
        'Rudolf', 'Ladislav', 'Antonin', 'Krystof', 'Dalibor', 'Simon', 'Vit', 'Tadeas', 'Prokop'],
    'Slovakia': ['Juraj', 'Martin', 'Tomas', 'Peter', 'Michal', 'Lukas', 'Marek', 'Filip', 
        'Samuel', 'Adam', 'Jakub', 'David', 'Oliver', 'Simon', 'Daniel', 'Patrik', 'Alex', 
        'Tobias', 'Richard', 'Branislav', 'Erik', 'Ivan', 'Jozef', 'Kristian', 'Matus', 
        'Sebastian', 'Viktor', 'Andreas', 'Radoslav', 'Miroslav', 'Pavol', 'Stefan', 'Marian', 
        'Lubomir', 'Dusan'],
    'Switzerland': ['Nico', 'Nino', 'Timo', 'Kevin', 'Marco', 'Leon', 'Luca', 'Jonas', 'Simon', 
        'David', 'Jan', 'Lars', 'Sven', 'Roman', 'Damien', 'Tristan', 'Gilles', 'Noah', 'Louis', 
        'Yannick', 'Reto', 'Benjamin', 'Dean', 'Eliot', 'Dario', 'Sandro', 'Fabian', 'Pascal', 
        'Andrin', 'Livio'],
    'Germany': ['Leon', 'Moritz', 'Tim', 'Lukas', 'Nico', 'Dominik', 'Philipp', 'Jonas', 
        'Maximilian', 'Felix', 'Tobias', 'Jan', 'Erik', 'Simon', 'David', 'Paul', 'Bennett', 
        'Marc', 'Alexander', 'Daniel', 'Kevin', 'Dennis', 'Marcel', 'Tom', 'Fabio', 'Julian', 
        'Niklas', 'Henri', 'Florian', 'Christoph', 'Manuel', 'Stefan', 'Andreas', 'Michael', 
        'Christian', 'Sebastian'],
    'Latvia': ['Rodrigo', 'Dans', 'Teodors', 'Rihards', 'Kristers', 'Oskars', 'Martins', 'Janis', 
        'Edgars', 'Kaspars', 'Andris', 'Gints', 'Maris', 'Uvis', 'Ralfs', 'Roberts', 'Arturs', 
        'Emils', 'Gustavs', 'Daniels', 'Rudolfs', 'Sandis', 'Elvis', 'Ivars', 'Haralds', 'Renars', 
        'Edzus', 'Raivis', 'Valters'],
    'Denmark': ['Nikolaj', 'Lars', 'Frederik', 'Mikkel', 'Oliver', 'Mathias', 'Jeppe', 'Rasmus', 
        'Mads', 'Jonas', 'Emil', 'Victor', 'Magnus', 'Noah', 'Oscar', 'Lucas', 'William', 
        'Alexander', 'Christian', 'Marcus', 'Tobias'],
}

EXTENDED_LAST_NAMES = {
    'Canada': ['Smith', 'Brown', 'Wilson', 'Campbell', 'Thompson', 'MacDonald', 'Clark', 
        'Johnston', 'Wright', 'Dubois', 'Dube', 'Lavoie', 'Gagnon', 'Bouchard', 'Leblanc', 
        'Gauthier', 'Poulin', 'Morin', 'Cote', 'Tremblay', 'Pelletier', 'Fortin', 'Simard', 
        'Lachance', 'Couture', 'Desjardins', 'Charbonneau', 'Beaulieu', 'Fontaine', 'Moreau', 
        'Girard', 'Lapointe', 'Savard', 'Boucher', 'Caron', 'Nadeau', 'Paquette', 'Martin', 
        'Bernard', 'Lefebvre', 'Turcotte', 'Ducharme', 'Houle', 'Fraser', 'Reid', 'Ross', 'Murray', 
        'Taylor', 'Anderson', 'Thomas', 'White', 'Harris', 'Walker', 'Young', 'King', 'Scott', 
        'Green', 'Baker', 'Adams', 'Nelson', 'Mitchell', 'Roberts', 'Turner', 'Phillips', 'Parker', 
        'Evans', 'Edwards', 'Collins', 'Stewart', 'Morris', 'Murphy', 'Cook', 'Rogers', 'Morgan', 
        'Bell', 'Kelly', 'Barnes', 'Henderson', 'Patterson', 'Grant', 'Wallace', 'Woods', 
        'Cole', 'West', 'Jordan', 'Owens', 'Reynolds', 'Fisher', 'Ellis', 'Harrison', 'Gibson', 
        'Mcdonald', 'Marshall', 'Webb'],
    'USA': ['Johnson', 'Miller', 'Williams', 'Jones', 'Brown', 'Davis', 'Anderson', 'Wilson', 
        'Taylor', 'Thomas', 'Jackson', 'White', 'Harris', 'Martin', 'Thompson', 'Robinson', 
        'Lewis', 'Walker', 'Young', 'Allen', 'King', 'Scott', 'Green', 'Baker', 'Adams', 'Nelson', 
        'Carter', 'Mitchell', 'Perez', 'Roberts', 'Turner', 'Phillips', 'Campbell', 'Parker', 
        'Evans', 'Edwards', 'Collins', 'Stewart', 'Morris', 'Murphy', 'Cook', 'Rogers', 'Morgan', 
        'Bell', 'Kelly', 'Barnes', 'Henderson', 'Patterson', 'Grant', 'Wallace', 'Woods', 
        'Cole', 'West', 'Jordan', 'Owens', 'Reynolds', 'Fisher', 'Ellis', 'Harrison', 'Gibson', 
        'Marshall', 'Webb', 'Washington', 'Tucker', 'Freeman', 'Henry', 'Vasquez', 
        'Snyder', 'Crawford', 'Jimenez', 'Porter', 'Mason', 'Shaw', 'Gordon', 'Wagner', 'Hunter', 
        'Romero', 'Hicks', 'Dixon', 'Hunt', 'Palmer', 'Holmes', 'Black', 'Robertson', 'Mills', 
        'Nichols', 'Knight', 'Ferguson', 'Rose', 'Hawkins', 'Dunn', 'Perkins', 'Hudson'],
    'Sweden': ['Andersson', 'Nilsson', 'Eriksson', 'Larsson', 'Olsson', 'Lindqvist', 
        'Petersson', 'Svensson', 'Gustafsson', 'Johansson', 'Persson', 'Lindberg', 
        'Lundberg', 'Holmberg', 'Blomqvist', 'Sandberg', 'Hedberg', 'Carlsson', 'Mattsson', 
        'Hansson', 'Bengtsson', 'Johnsson', 'Fransson', 'Eliasson', 'Danielsson', 'Mansson', 
        'Pettersson', 'Samuelsson', 'Lindstrom', 'Engstrom', 'Nordstrom', 'Bergman', 'Bergstrom', 
        'Berglund', 'Bergqvist', 'Berggren', 'Sjostrom', 'Sjogren', 'Sjolund', 'Sjoberg', 
        'Ekstrom', 'Ekberg', 'Eklund', 'Ekman', 'Ekholm', 'Falk', 'Falkman', 'Falkner', 'Strom', 
        'Stromberg', 'Stromgren', 'Stromlund', 'Stromqvist', 'Holm', 'Holmqvist', 'Holmgren', 
        'Holmstrom', 'Holmlund', 'Lind', 'Lindgren', 'Lindholm', 'Lindmark'],
    'Finland': ['Nieminen', 'Virtanen', 'Makinen', 'Hamalainen', 'Koskinen', 'Jarvinen', 
        'Lehtonen', 'Lehtinen', 'Saarinen', 'Laitinen', 'Kinnunen', 'Turunen', 'Salminen', 
        'Heikkinen', 'Heikkila', 'Karjalainen', 'Lahtinen', 'Ahonen', 'Leppanen', 'Jokinen', 
        'Mattila', 'Niemi', 'Hakkarainen', 'Hiltunen', 'Moilanen', 'Ahola', 'Koskela', 'Kettunen', 
        'Harju', 'Rasanen', 'Tolonen', 'Partanen', 'Tuominen', 'Karppinen', 'Ketola', 'Karkkainen', 
        'Kemppainen', 'Kemppi', 'Aalto', 'Aaltonen', 'Korhonen', 'Laakso', 'Laaksonen', 'Saari', 
        'Saarela', 'Saarelainen'],
    'Russia': ['Ivanov', 'Smirnov', 'Kuznetsov', 'Popov', 'Vasiliev', 'Petrov', 'Sokolov', 
        'Mikhailov', 'Novikov', 'Morozov', 'Volkov', 'Alekseev', 'Lebedev', 'Semenov', 
        'Egorov', 'Pavlov', 'Kozlov', 'Stepanov', 'Nikolaev', 'Orlov', 'Andreev', 'Makarov', 
        'Nikitin', 'Zakharov', 'Soloviev', 'Borisov', 'Yakovlev', 'Grigoriev', 'Romanov', 
        'Vorobyov', 'Sergeev', 'Kuzmin', 'Frolov', 'Aleksandrov', 'Dmitriev', 'Korolev', 'Gusev', 
        'Kiselev', 'Ilyin', 'Maksimov', 'Polyakov', 'Vinogradov', 'Kovalev', 'Belov', 
        'Medvedev', 'Antonov', 'Tarasov', 'Zhuravlev', 'Baranov', 'Filippov', 'Komarov', 'Davydov', 
        'Belyaev', 'Gerasimov', 'Bogdanov', 'Osipov', 'Sidorov', 'Matveev', 'Titov', 'Markov', 
        'Mironov', 'Krylov', 'Kulikov', 'Karpov', 'Vlasov', 'Maslov', 'Isakov', 'Tikhonov', 
        'Aksyonov', 'Gavrilov', 'Rodionov', 'Kotov', 'Gorbunov', 'Kudryavtsev', 'Bykov', 'Zuev', 
        'Tretyakov', 'Savelyev'],
    'Czech': ['Novak', 'Svoboda', 'Dvorak', 'Cerny', 'Cerna', 'Prochazka', 'Kucera', 'Marek', 
        'Pospisil', 'Hajek', 'Kral', 'Ruzicka', 'Benes', 'Fiala', 'Sedlacek', 'Dolezal', 'Zeman', 
        'Kolar', 'Navratil', 'Cermak', 'Urban', 'Vanek', 'Blazek', 'Kriz', 'Kovarik', 'Bartos', 
        'Vlcek', 'Polak', 'Musil', 'Kovar'],
    'Slovakia': ['Horvath', 'Kovac', 'Varga', 'Toth', 'Nagy', 'Balog', 'Szabo', 'Molnar', 'Balazs', 
        'Nemeth', 'Farkas', 'Lakatos', 'Meszaros', 'Olah', 'Simon', 'Racz', 'Fekete', 'Szilagyi', 
        'Torok', 'Feher', 'Balint', 'Biro', 'Kiraly', 'Juhasz', 'Papp', 'Takacs', 'Hudak', 
        'Kollar', 'Urban', 'Kral', 'Duda', 'Hruska', 'Benko', 'Fabian', 'Gaspar', 'Kiss', 'Lukac', 
        'Macek', 'Ondrus', 'Polak', 'Sabol', 'Timko', 'Vasko'],
    'Switzerland': ['Muller', 'Meier', 'Schmid', 'Keller', 'Schneider', 'Huber', 'Meyer', 
        'Koch', 'Baumann', 'Frei', 'Zimmermann', 'Moser', 'Widmer', 'Wyss', 'Brunner', 'Gerber', 
        'Berger', 'Steiner', 'Fischer', 'Graf', 'Bachmann', 'Bader', 'Baer', 'Ballmer', 'Balsiger', 
        'Bamberger', 'Bangerter'],
    'Germany': ['Muller', 'Schmidt', 'Schneider', 'Fischer', 'Meyer', 'Wagner', 'Becker', 
        'Hoffmann', 'Schulz', 'Koch', 'Bauer', 'Richter', 'Klein', 'Wolf', 'Schroder', 'Neumann', 
        'Schwarz', 'Zimmermann', 'Kruger', 'Braun', 'Hofmann', 'Lange', 'Schmitt', 'Werner', 
        'Schmitz', 'Krause', 'Meier', 'Lehmann', 'Schmid', 'Schulze', 'Maier', 'Kohler', 
        'Herrmann', 'Konig', 'Walter', 'Mayer', 'Huber', 'Kaiser', 'Fuchs', 'Peters', 'Lang', 
        'Scholz', 'Moller', 'Weiss', 'Jung', 'Hahn', 'Schubert', 'Vogel', 'Friedrich', 'Keller', 
        'Gunther', 'Frank', 'Berger', 'Winkler', 'Roth', 'Beck', 'Lorenz', 'Baumann', 'Franke', 
        'Albrecht', 'Schuster', 'Simon', 'Ludwig'],
    'Latvia': ['Berzins', 'Kalnins', 'Ozolins', 'Jansons', 'Ozols', 'Liepins', 'Krumins', 
        'Balodis', 'Eglitis', 'Zarins', 'Vitols', 'Klavins', 'Karklins', 'Petersons', 'Abolins', 
        'Abele', 'Apinis', 'Apsitis', 'Augulis', 'Aunins', 'Avotins', 'Balins'],
    'Denmark': ['Nielsen', 'Jensen', 'Hansen', 'Andersen', 'Pedersen', 'Christensen', 'Larsen', 
        'Sorensen', 'Rasmussen', 'Jorgensen', 'Petersen', 'Madsen', 'Kristensen', 'Olsen', 
        'Thomsen', 'Christiansen', 'Poulsen', 'Johansen', 'Moller', 'Mortensen', 'Knudsen', 
        'Jakobsen'],
}

# Fallback pools for any legacy/unknown nationality label.
EXTENDED_FIRST_NAMES["Other"] = (EXTENDED_FIRST_NAMES["Slovakia"]
                                 + EXTENDED_FIRST_NAMES["Switzerland"])
EXTENDED_LAST_NAMES["Other"] = (EXTENDED_LAST_NAMES["Slovakia"]
                                + EXTENDED_LAST_NAMES["Switzerland"])

# Extended birthplace data for international depth
EXTENDED_BIRTHPLACES = {
    "Canada": [
        "Toronto, ON", "Montreal, QC", "Vancouver, BC", "Calgary, AB", "Edmonton, AB", 
        "Winnipeg, MB", "Ottawa, ON", "Halifax, NS", "Quebec City, QC", "Mississauga, ON",
        "London, ON", "Kelowna, BC", "Regina, SK", "Saskatoon, SK", "Thunder Bay, ON",
        "Hamilton, ON", "Kitchener, ON", "Victoria, BC", "Windsor, ON", "Oshawa, ON",
        "Barrie, ON", "Guelph, ON", "Kingston, ON", "Sudbury, ON", "Sault Ste. Marie, ON",
        "Prince George, BC", "Red Deer, AB", "Lethbridge, AB", "Medicine Hat, AB", "Grande Prairie, AB",
        "Brandon, MB", "Portage la Prairie, MB", "Fredericton, NB", "Saint John, NB", "Charlottetown, PE",
        "St. John's, NL", "Whitehorse, YT", "Yellowknife, NT", "Iqaluit, NU"
    ],
    "USA": [
        "Boston, MA", "Chicago, IL", "Minneapolis, MN", "Detroit, MI", "Buffalo, NY", 
        "St. Paul, MN", "New York, NY", "Grand Forks, ND", "Pittsburgh, PA", "Anchorage, AK",
        "Madison, WI", "Ann Arbor, MI", "St. Louis, MO", "Philadelphia, PA", "Las Vegas, NV",
        "Denver, CO", "Portland, OR", "Seattle, WA", "Los Angeles, CA", "San Jose, CA",
        "Phoenix, AZ", "Dallas, TX", "Houston, TX", "Atlanta, GA", "Miami, FL",
        "Tampa, FL", "Nashville, TN", "Columbus, OH", "Cleveland, OH", "Cincinnati, OH",
        "Indianapolis, IN", "Milwaukee, WI", "Kansas City, MO", "Omaha, NE", "Salt Lake City, UT",
        "Boise, ID", "Spokane, WA", "Billings, MT", "Fargo, ND", "Sioux Falls, SD"
    ],
    "Sweden": [
        "Stockholm", "Gothenburg", "Malmo", "Uppsala", "Linkoping", 
        "Vasteras", "Orebro", "Umea", "Lulea", "Karlstad",
        "Helsingborg", "Jonkoping", "Norrkoping", "Lund", "Vasteras",
        "Gavle", "Boras", "Eskilstuna", "Halmstad", "Kristianstad",
        "Trollhattan", "Uddevalla", "Skelleftea", "Karlskrona", "Falun",
        "Sandviken", "Borlange", "Kiruna", "Ostersund", "Visby"
    ],
    "Finland": [
        "Helsinki", "Tampere", "Turku", "Espoo", "Vantaa", 
        "Oulu", "Jyvaskyla", "Kuopio", "Lahti", "Pori",
        "Rovaniemi", "Vaasa", "Joensuu", "Lappeenranta", "Hameenlinna",
        "Rauma", "Savonlinna", "Seinajoki", "Mikkeli", "Kotka",
        "Kouvola", "Porvoo", "Riihimaki", "Tornio", "Kajaani",
        "Iisalmi", "Ylivieska", "Raahe", "Forssa", "Pietarsaari"
    ],
    "Russia": [
        "Moscow", "St. Petersburg", "Chelyabinsk", "Magnitogorsk", "Yaroslavl", 
        "Yekaterinburg", "Omsk", "Novosibirsk", "Kazan", "Ufa",
        "Volgograd", "Rostov-on-Don", "Krasnoyarsk", "Perm", "Voronezh",
        "Saratov", "Krasnodar", "Tolyatti", "Izhevsk", "Barnaul",
        "Vladivostok", "Irkutsk", "Khabarovsk", "Novokuznetsk", "Ryazan",
        "Tula", "Lipetsk", "Penza", "Astrakhan", "Naberezhnyye Chelny"
    ],
    "Czech": [
        "Prague", "Brno", "Ostrava", "Kladno", "Plzen", 
        "Liberec", "Olomouc", "Pardubice", "Zlin", "Karlovy Vary",
        "Hradec Kralove", "Ceske Budejovice", "Usti nad Labem", "Teplice", "Most",
        "Chomutov", "Jihlava", "Trebic", "Frydek-Mistek", "Karvina",
        "Prerov", "Havlickuv Brod", "Trinec", "Vsetin", "Litvinov"
    ],
    "Slovakia": [
        "Bratislava", "Kosice", "Presov", "Zilina", "Banska Bystrica",
        "Nitra", "Trnava", "Trencin", "Martin", "Poprad"
    ],
    "Switzerland": [
        "Zurich", "Geneva", "Basel", "Lausanne", "Bern",
        "Winterthur", "Lucerne", "St. Gallen", "Lugano", "Biel"
    ],
    "Germany": [
        "Berlin", "Hamburg", "Munich", "Cologne", "Frankfurt",
        "Stuttgart", "Dusseldorf", "Leipzig", "Dortmund", "Essen"
    ],
    "Latvia": [
        "Riga", "Daugavpils", "Liepaja", "Jelgava", "Jurmala",
        "Ventspils", "Rezekne", "Valmiera", "Jekabpils", "Ogre"
    ],
    "Denmark": [
        "Copenhagen", "Aarhus", "Odense", "Aalborg", "Esbjerg",
        "Randers", "Kolding", "Horsens", "Vejle", "Roskilde"
    ],
    "Other": [
        "Bratislava, SVK", "Kosice, SVK", "Vienna, AUT", "Graz, AUT", "Bern, CHE", 
        "Zurich, CHE", "Basel, CHE", "Berlin, DEU", "Munich, DEU", "Cologne, DEU",
        "Hamburg, DEU", "Dresden, DEU", "Leipzig, DEU", "Ljubljana, SVN", "Maribor, SVN",
        "Oslo, NOR", "Bergen, NOR", "Trondheim, NOR", "Copenhagen, DNK", "Aarhus, DNK",
        "Odense, DNK", "Aalborg, DNK", "Riga, LVA", "Vilnius, LTU", "Tallinn, EST",
        "Minsk, BLR", "Kiev, UKR", "Lviv, UKR", "Zagreb, HRV", "Split, HRV"
    ]
}

# League structures for different database sizes - Updated with authentic real-world data
LEAGUE_STRUCTURES = {
    "Small": [
        {"name": "National Hockey League", "level": 1, "teams": 32, "country": "North America"},
        {"name": "American Hockey League", "level": 2, "teams": 32, "country": "North America"}
    ],
    "Medium": [
        {"name": "National Hockey League", "level": 1, "teams": 32, "country": "North America"},
        {"name": "American Hockey League", "level": 2, "teams": 32, "country": "North America"},
        {"name": "ECHL", "level": 3, "teams": 24, "country": "North America"},
        {"name": "Swedish Hockey League", "level": 1, "teams": 14, "country": "Sweden"},
        {"name": "Finnish Liiga", "level": 1, "teams": 16, "country": "Finland"}
    ],
    "Large": [
        {"name": "National Hockey League", "level": 1, "teams": 32, "country": "North America"},
        {"name": "American Hockey League", "level": 2, "teams": 32, "country": "North America"},
        {"name": "ECHL", "level": 3, "teams": 26, "country": "North America"},
        {"name": "SPHL", "level": 4, "teams": 12, "country": "North America"},
        {"name": "Swedish Hockey League", "level": 1, "teams": 14, "country": "Sweden"},
        {"name": "HockeyAllsvenskan", "level": 2, "teams": 14, "country": "Sweden"},
        {"name": "Finnish Liiga", "level": 1, "teams": 16, "country": "Finland"},
        {"name": "Mestis", "level": 2, "teams": 12, "country": "Finland"},
        {"name": "KHL", "level": 1, "teams": 23, "country": "Russia"},
        {"name": "VHL", "level": 2, "teams": 24, "country": "Russia"},
        {"name": "Czech Extraliga", "level": 1, "teams": 14, "country": "Czech"},
        {"name": "Swiss National League", "level": 1, "teams": 14, "country": "Other"}
    ],
    "Massive": [
        {"name": "National Hockey League", "level": 1, "teams": 32, "country": "North America"},
        {"name": "American Hockey League", "level": 2, "teams": 32, "country": "North America"},
        {"name": "ECHL", "level": 3, "teams": 26, "country": "North America"},
        {"name": "SPHL", "level": 4, "teams": 12, "country": "North America"},
        {"name": "FHL", "level": 5, "teams": 8, "country": "North America"},
        {"name": "LNAH", "level": 5, "teams": 6, "country": "North America"},
        {"name": "Swedish Hockey League", "level": 1, "teams": 14, "country": "Sweden"},
        {"name": "HockeyAllsvenskan", "level": 2, "teams": 14, "country": "Sweden"},
        {"name": "HockeyEttan", "level": 3, "teams": 48, "country": "Sweden"},
        {"name": "Finnish Liiga", "level": 1, "teams": 16, "country": "Finland"},
        {"name": "Mestis", "level": 2, "teams": 12, "country": "Finland"},
        {"name": "Suomi-sarja", "level": 3, "teams": 24, "country": "Finland"},
        {"name": "KHL", "level": 1, "teams": 23, "country": "Russia"},
        {"name": "VHL", "level": 2, "teams": 24, "country": "Russia"},
        {"name": "MHL", "level": 3, "teams": 32, "country": "Russia"},
        {"name": "Czech Extraliga", "level": 1, "teams": 14, "country": "Czech"},
        {"name": "Czech 1.Liga", "level": 2, "teams": 14, "country": "Czech"},
        {"name": "Swiss National League", "level": 1, "teams": 14, "country": "Other"},
        {"name": "Swiss League", "level": 2, "teams": 10, "country": "Other"},
        {"name": "DEL", "level": 1, "teams": 14, "country": "Other"},
        {"name": "DEL2", "level": 2, "teams": 14, "country": "Other"},
        {"name": "ICEHL", "level": 1, "teams": 13, "country": "Other"},
        {"name": "Slovak Extraliga", "level": 1, "teams": 12, "country": "Other"},
        {"name": "Norwegian Eliteserien", "level": 1, "teams": 10, "country": "Other"},
        {"name": "Danish Metal Ligaen", "level": 1, "teams": 9, "country": "Other"}
    ]
}

# Share of $12M+ franchise slots that may hold a 90+ player
# (2026-12-24 gen-inflation tune: was 95+ with a top-8 cap and a min-5
# promotion backstop; now 90+ is the handful tier, 95+ capped at 2 by
# rarity normalization, no promotion backstop). Tuned so a fresh league
# lands ~6-12 at 90+ (qa_generation_distribution.py).
_R3_GENERATIONAL_SHARE = 0.60
# Chance a new league opens with a generational skater already in it.
LEAGUE_GENERATIONAL_CHANCE = 0.75

# R3 (2026-10-13): EVERY attribute that feeds Player.overall_rating()
# (game_classes.py) must scale with quality_modifier, by position group.
# Previously only ~half the overall weight was scaled (the "core" list in
# _set_enhanced_attributes); the rest kept the fixed 50-90 constructor
# defaults, so even max-quality rolls topped out ~87 and the generational
# gates had nothing to gate. These lists MIRROR overall_rating's inputs
# exactly -- if overall_rating gains an attribute, add it here too (the
# test_r3_quality_dial.py anti-rot test enforces the mirror).
_R3_QUALITY_ATTRS = {
    # Skaters: union of the CENTER / WING / DEFENSE overall inputs.
    # Position-specific precision is unnecessary: quality is quality, and
    # the overall formula simply ignores the attrs it doesn't read.
    "skater": [
        'skating', 'shooting', 'shooting_accuracy', 'shooting_power',
        'passing', 'passing_accuracy', 'passing_creativity',
        'deking', 'stickhandling', 'vision', 'hockey_iq',
        'offensive_awareness', 'defensive_awareness',
        'faceoffs', 'faceoff_wins', 'composure', 'endurance',
        'determination', 'off_the_puck', 'one_timer', 'loose_puck',
        'wristshot', 'slapshot', 'backhand', 'screen_shots',
        'strength', 'checking', 'bodycheck', 'shot_blocking',
        'pokecheck', 'anticipation', 'aggressiveness', 'balance',
        'pressure_player',
    ],
    "goalie": [
        'goaltending', 'reflexes', 'positioning', 'rebound_control',
        'puck_handling', 'glove_hand', 'stick_side', 'breakaway_skill',
        'confidence', 'focus', 'composure',
    ],
}
# Non-overall attributes that were already quality-scaled before R3 --
# kept scaled for continuity (personality/flavor, not ratings).
_R3_QUALITY_ATTRS_FLAVOR = [
    'teamwork', 'leadership', 'discipline', 'flair',
    'puck_control', 'puck_protection', 'stamina',
]



def _interp_pts(pts, x):
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def seed_prior_season_stats(player, team_name="", season=2025):
    """Seed last season's NHL line for a generated player.

    Lane C 2026-12-29 (footage: draft card GP/G/A/PTS all zero).
    Stored where history/profile/almanac already read it --
    ``season_history`` stint (game_classes _STINT_STAT_MAP keys) --
    plus ``prior_season_stats`` (PlayerStats) for card/compare
    fallbacks. Current-season ``player.stats`` stays zero: seeding
    it would pollute leaders/awards/GP ledger all season.
    Production scales with overall/age/position (D score less,
    goalies get GP/W/SV%/GAA inputs), seeded per player id so
    re-generation of the same player is stable. Idempotent: a
    player who already has history is left alone. Teenagers get
    no NHL line (a zero card for an 18yo prospect is correct).
    Returns True if a line was seeded."""
    try:
        if getattr(player, "season_history", None):
            return False
        age = int(getattr(player, "age", 0) or 0)
        if age <= 19:
            return False
        ovr = float(player.overall_rating())
        pos = getattr(getattr(player, "primary_position", None),
                      "value", "")
        rng = random.Random(
            f"prior-season|{getattr(player, 'id', '')}|{age}")
        # Games: role by overall, partial seasons for the young/old.
        if pos == "G":
            gp_mu = _interp_pts([(62, 10), (70, 24), (75, 36),
                                 (80, 50), (85, 58), (90, 63)], ovr)
        else:
            gp_mu = _interp_pts([(62, 18), (68, 38), (72, 55),
                                 (76, 68), (80, 76), (85, 80)], ovr)
        if age <= 21:
            gp_mu *= 0.45 + 0.25 * (age - 19)   # 20yo .45, 21yo .70
            if ovr < 72:
                gp_mu *= 0.5
        elif age >= 34:
            gp_mu *= max(0.55, 1.0 - 0.06 * (age - 33))
        gp = int(round(max(0, min(68 if pos == "G" else 82, rng.gauss(gp_mu, 6)))))
        if gp < 3:
            return False
        from game_classes import PlayerStats, _team_abbr_safe
        st = PlayerStats()
        st.games_played = gp
        if pos == "G":
            sv_pct = min(0.935, max(0.875, _interp_pts(
                [(68, 0.888), (75, 0.898), (80, 0.905),
                 (85, 0.912), (90, 0.920)], ovr)
                + rng.gauss(0, 0.004)))
            sa = int(round(gp * rng.uniform(27, 33)))
            ga = int(round(sa * (1.0 - sv_pct)))
            sv = max(0, sa - ga)
            win_rate = min(0.62, max(0.25, 0.30 + (sv_pct - 0.888) * 9
                                     + rng.gauss(0, 0.05)))
            wins = int(round(gp * win_rate))
            otl = int(round((gp - wins) * rng.uniform(0.12, 0.25)))
            st.wins, st.ot_losses = wins, otl
            st.losses = max(0, gp - wins - otl)
            st.shots_against, st.saves, st.goals_against = sa, sv, ga
            st.shutouts = int(round(gp * max(
                0.0, (sv_pct - 0.895) * 3.2) * rng.uniform(0.4, 1.4)))
            st.minutes_played = round(gp * rng.uniform(57, 60), 1)
            st.save_percentage = round(sv / sa, 3) if sa else 0.0
            st.goals_against_avg = round(
                ga * 60.0 / st.minutes_played, 2) if st.minutes_played else 0.0
        else:
            is_d = pos in ("LD", "RD", "D")
            ppg = _interp_pts(
                [(62, 0.08), (68, 0.16), (72, 0.24), (76, 0.36),
                 (80, 0.50), (85, 0.70), (90, 0.88)] if is_d else
                [(62, 0.12), (68, 0.24), (72, 0.36), (76, 0.52),
                 (80, 0.72), (85, 0.98), (88, 1.14), (90, 1.28),
                 (94, 1.48)], ovr)
            pts = int(round(gp * ppg * rng.uniform(0.82, 1.18)))
            g_share = rng.uniform(0.20, 0.32) if is_d else rng.uniform(0.36, 0.48)
            st.goals = int(round(pts * g_share))
            st.assists = max(0, pts - st.goals)
            st.shots = int(round(st.goals * rng.uniform(6.5, 10.5)
                                 + gp * rng.uniform(0.4, 1.2)))
            st.penalties_in_minutes = int(round(
                gp * rng.uniform(0.15, 0.55 if is_d else 0.4)))
            st.plus_minus = int(round(rng.gauss(
                (ovr - 74) * 0.9, 9)))
        player.prior_season_stats = st
        player.season_history = [{
            "season": int(season),
            "team": _team_abbr_safe(team_name or
                                    getattr(player, "team_name", "")),
            "gp": st.games_played, "g": st.goals, "a": st.assists,
            "pim": st.penalties_in_minutes, "shots": st.shots,
            "w": st.wins, "l": st.losses, "sv": st.saves,
            "sa": st.shots_against, "ga": st.goals_against,
            "so": st.shutouts, "prior_seeded": True,
        }]
        # Career counters include at least the seeded season.
        try:
            player.nhl_games_played = max(
                int(getattr(player, "nhl_games_played", 0) or 0), gp)
            player.career_goals = max(
                int(getattr(player, "career_goals", 0) or 0), st.goals)
            player.career_assists = max(
                int(getattr(player, "career_assists", 0) or 0), st.assists)
            player.career_points = max(
                int(getattr(player, "career_points", 0) or 0),
                st.goals + st.assists)
            player.career_wins = max(
                int(getattr(player, "career_wins", 0) or 0), st.wins)
            player.career_shutouts = max(
                int(getattr(player, "career_shutouts", 0) or 0),
                st.shutouts)
        except Exception:
            pass
        return True
    except Exception:
        return False

class DatabaseGenerator:
    """Enhanced database generator with multiple realism levels"""
    
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.generated_players = []
        self.generated_teams = []
        self.generated_leagues = []
        # Fantasy-draft starts are an even playing field: when True, the
        # day-one cap situations (payroll targets + compliance backstop)
        # are skipped so the draft pool is unshaped. Set by main.py from
        # the launcher's fantasy_draft option before generation.
        self.fantasy_draft_mode = False
        # Full names already dealt in this database (beta11 lane C:
        # re-roll duplicates so org pools are not 12% repeat names).
        self._used_names = set()
        
    def generate_comprehensive_database(self, progress_callback=None) -> League:
        """Generate a complete hockey database based on configuration"""
        
        def update_progress(percentage, status, detail=""):
            if progress_callback:
                progress_callback(percentage, status, detail)
        
        update_progress(0, f"Initializing {self.config.name}...")
        print(f"Generating {self.config.name}...")
        print(f"Target: {self.config.total_players:,} players across {self.config.leagues_count} leagues")
        
        # Create main league container
        main_league = League("Global Hockey Database")
        
        # Clear auto-generated teams since we want to create our own
        main_league.teams.clear()
        
        update_progress(10, "Creating league structure...", "Building teams and leagues")
        
        # Generate league structure (custom list wins; else fall back to size presets)
        # PD-08 residual: the recommended "Default" preset had no
        # LEAGUE_STRUCTURES entry and crashed generation outright
        # (KeyError: 'Default') unless the wizard supplied league_infos.
        league_data = (self.config.league_infos
                       or LEAGUE_STRUCTURES.get(
                           self.config.name.split()[0],
                           LEAGUE_STRUCTURES["Small"]))
        
        # Generate teams for each league and track NHL/AHL teams
        teams_created = 0
        total_leagues = len(league_data)
        nhl_teams = []
        ahl_teams = []
        
        for i, league_info in enumerate(league_data):
            update_progress(10 + (i / total_leagues) * 15, 
                          f"Creating {league_info['name']}...", 
                          f"League {i+1} of {total_leagues}")
            
            league_teams = self._generate_league_teams(league_info)
            
            # Track NHL and AHL teams for affiliation
            if league_info['name'] == "National Hockey League":
                nhl_teams = league_teams
            elif league_info['name'] == "American Hockey League":
                ahl_teams = league_teams
                
            for team in league_teams:
                main_league.teams.append(team)
                teams_created += 1
        
        # Set up NHL-AHL affiliations
        if nhl_teams and ahl_teams:
            self._assign_ahl_affiliations(nhl_teams, ahl_teams)
        
        print(f"Created {teams_created} teams across {len(league_data)} leagues")
        update_progress(25, f"Created {teams_created} teams", f"Across {len(league_data)} leagues")
        
        # Calculate player distribution
        players_per_team = int(self.config.total_players * self.config.depth_factor / teams_created)
        total_needed = teams_created * players_per_team
        
        print(f"Generating approximately {players_per_team} players per team...")
        update_progress(30, "Generating team rosters...", f"Target: {players_per_team} players per team")
        
        # Generate players for each team
        players_created = 0
        for i, team in enumerate(main_league.teams):
            update_progress(30 + (i / teams_created) * 35, 
                          f"Generating roster for {team.team_name}...", 
                          f"Team {i+1} of {teams_created}")
            
            team_players = self._generate_team_roster(team, players_per_team)
            players_created += len(team_players)
        
        # Day-one cap posture is set by the perceived-pricing pass at
        # the end of generation (salary_cap_system.
        # apply_generation_perceived_salaries rescales each NHL club
        # to its public real_cap_data target). The old proportional
        # salary scaling here read truth-priced payrolls; removed in
        # the lane-C second pass so no truth-priced salary feeds
        # generation. _apply_day_one_cap_situations remains only as
        # the external compliance backstop (_enforce_nhl_cap_compliance).
        
        update_progress(65, "Generating free agent pool...", f"{players_created:,} team players created")
        
        # Generate free agents pool
        free_agents_count = max(150, int(self.config.total_players * 0.15))
        free_agents = self._generate_free_agents(free_agents_count)
        main_league.free_agents.extend(free_agents)
        players_created += len(free_agents)

        # D41 Phase 1: scout-speculation tiering. At generation there's no
        # user team yet, so tier with a neutral default eye; set_user_team
        # re-tiers through the user's actual head scout.
        try:
            from scout_tiering import tier_player as _tier_p
            for _fa in free_agents:
                try:
                    _tier_p(_fa, None)
                except Exception:
                    continue
        except Exception:
            pass
        
        # Generate free agent staff (staff pool expansion, Muck 2026-10-02:
        # dense + diverse so every position has real options).
        # Target ~450: deep enough for genuine choice at every position,
        # small enough that save/load stays fast (Staff objects are tiny).
        free_agent_staff_count = max(840, int(len(main_league.teams) * 28))
        free_agent_staff = self._generate_free_agent_staff(free_agent_staff_count)
        main_league.free_agent_staff.extend(free_agent_staff)

        # Generate overseas coaching talent (European clubs). Scouted and
        # approached like free agents -- no NHL contract to wait out.
        overseas_staff = self._generate_overseas_staff(40)
        main_league.overseas_staff.extend(overseas_staff)

        update_progress(80, "Generating prospect pools...", f"{len(free_agents)} free agents, {len(free_agent_staff)} staff created")
        
        # Generate prospects pool for upcoming drafts
        prospects = self._generate_prospects_pool(self.config.prospects_per_draft * 3)
        main_league.draft_prospects.extend(prospects)
        players_created += len(prospects)

        # Lane E v102: seed the living prospect world (junior/Euro/
        # minor pyramid depth cohorts + core top-ups, clubs assigned)
        # so draft classes are produced by leagues, EHM-style, instead
        # of dealt fresh each summer. Guarded: a seed failure must not
        # break database generation (build_draft_pool falls back to
        # fresh classes and re-seeds).
        try:
            import prospect_world as _pw
            _seed = _pw.seed_initial(
                main_league,
                season_year=int(getattr(main_league, "season_year",
                                        2026) or 2026))
            players_created += int(_seed.get("pool", 0))
            print(f"Prospect world seeded: {_seed.get('pool', 0)} "
                  f"depth/core players across the league pyramid")
        except Exception as _pwe:
            print(f"Prospect world seed skipped (non-fatal): {_pwe}")
        
        update_progress(95, "Finalizing database...", f"{len(prospects)} prospects created")
        
        # Generate staff for teams
        self._generate_team_staff(main_league.teams)

        # Muck 2026-10-02: verify EVERY NHL club (all 32, not just the
        # user's) starts fully staffed; backfill any gaps immediately.
        # Never raises -- a failed verification just logs.
        try:
            _gaps = verify_all_teams_staffed(main_league)
            if _gaps:
                debug_print(f"Staff verification found gaps in {len(_gaps)} teams; backfilling...")
                backfill_team_staff(main_league)
                _gaps2 = verify_all_teams_staffed(main_league)
                if _gaps2:
                    debug_print(f"Staff gaps remain after backfill: {list(_gaps2.keys())}")
                else:
                    debug_print("Staff backfill complete: all NHL clubs fully staffed.")
        except Exception as _sve:
            debug_print(f"Staff verification skipped (non-fatal): {_sve}")

        # Jersey numbers: seed every club's real retired numbers (plus
        # league-wide 99), then deal numbers in seniority order so
        # established players land their favorites.
        try:
            import immortality as _im
            _yr = int(getattr(main_league, "season_year", 2026) or 2026)
            for _t in main_league.teams:
                try:
                    _im.seed_retired_numbers(_t)
                    _im.initial_number_assignment(_t, _yr)
                except Exception:
                    continue
        except Exception:
            pass

        # Link family members across the league (rare shared surnames)
        # and seed their relationships warm -- brothers start close.
        self._link_family_members(main_league)
        
        # Generate league schedule if needed
        if hasattr(main_league, 'generate_schedule'):
            main_league.generate_schedule()
        
        update_progress(100, "Database generation complete!", f"Total: {players_created:,} players")
        
        print(f"Database generation complete!")
        print(f"Total players generated: {players_created:,}")
        print(f"Teams: {teams_created}")
        print(f"Free agents: {len(free_agents)}")
        print(f"Prospects: {len(prospects)}")

        # P-5 is enforced at creation time by name_safety (star-surname
        # filter in the name generators) -- see the note in
        # main.setup_new_game for why there is no post-hoc scrub.

        # Rarity normalization (GEN-INFLATION TUNE 2026-12-24; extends
        # the Oct-2026 top-8-at-95+ rule). Backstop quotas on team
        # rosters, position-aware so forwards cannot crowd out D/G at
        # the top (fresh leagues dealt 90+ to 34-41 forwards and ZERO
        # defencemen/goalies): 95+ <= 2 total, 90+ <= F7/D2/G1,
        # 85+ <= F34/D16/G8 (58; NHL-realistic band 30-60). Organic
        # generation should land inside these; the backstop only
        # compresses excess, spreading targets below the threshold
        # (84, 84, ... 83, ...) instead of piling everyone on one
        # number. Salaries/contracts are untouched (cap shape kept).
        # FAIL LOUD headless (R1 lesson): a silent skip poisons the pool.
        try:
            def _grp(_p):
                _pos = getattr(getattr(_p, "primary_position", None),
                               "value", "")
                if _pos == "G":
                    return "G"
                return "D" if _pos in ("LD", "RD", "D") else "F"
            _pool = []
            for _t in main_league.teams:
                for _p in (_t.roster or []):
                    try:
                        _pool.append((_p.overall_rating(), _p))
                    except Exception as _e1:
                        debug_print(
                            f"rarity normalization: skipping player "
                            f"{getattr(_p, 'id', '?')}: {_e1}")
            for _thr, _quota, _spread in (
                    (95, {"F": 2, "D": 2, "G": 2}, 16),
                    (90, {"F": 7, "D": 2, "G": 1}, 16),
                    (85, {"F": 34, "D": 16, "G": 8}, 24)):
                # 95+ quota is 2 TOTAL, enforced via the shared counter:
                _kept_total = [0]
                for _g in ("F", "D", "G"):
                    _ranked = sorted(
                        [(o, pl) for o, pl in _pool
                         if o >= _thr and _grp(pl) == _g],
                        key=lambda x: -x[0])
                    _keep = _quota[_g]
                    if _thr == 95:
                        _keep = max(0, min(_keep, 2 - _kept_total[0]))
                    _kept_total[0] += min(_keep, len(_ranked))
                    for _i, (_ovr, _p) in enumerate(_ranked[_keep:]):
                        _target = (_thr - 1) - (_i // _spread)
                        self._scale_player_to_overall(_p, _target)
                # Rescore before the next threshold (scaled players may
                # still sit in the next band down, correctly).
                _pool = [(_p.overall_rating(), _p) for _o, _p in _pool]
        except Exception as _e:
            print("!" * 78)
            print("!!! Rarity normalization FAILED -- pool may exceed "
                  "the 95+/90+/85+ quotas !!!")
            print(f"!!! Cause: {type(_e).__name__}: {_e}")
            print("!" * 78)
            if getattr(self, '_headless_sim', False):
                raise

        self._crown_league_stars(main_league)

        # Prior-season production (Lane C 2026-12-29): seed last
        # season's line for the whole generated pool AFTER rarity
        # normalization (final overalls) and BEFORE perceived pricing,
        # so public production legitimately informs day-one salary
        # via salary_cap_system._performance_adj's prior fallback.
        try:
            for _t in main_league.teams:
                if getattr(_t, "league_name", "") != "National Hockey League":
                    continue
                for _b in ("roster", "ahl_roster", "prospects"):
                    for _p in (getattr(_t, _b, None) or []):
                        seed_prior_season_stats(_p, _t.team_name)
            for _p in (getattr(main_league, "free_agents", None) or []):
                seed_prior_season_stats(_p, "Free Agent")
        except Exception as _e_prior:
            debug_print(f"prior-season seeding FAILED: {_e_prior}")

        # Fog integrity (prompt-pack lane C second pass): price every
        # day-one contract from perceived/public inputs only, after
        # assembly/rarity so talent quotas are untouched. Roster
        # payroll rescales to each club's public cap posture; FA/org/
        # draft pools price raw perceived. See salary_cap_system.
        try:
            from salary_cap_system import (
                apply_generation_perceived_salaries as _perceived)
            _perceived(main_league.teams,
                       getattr(main_league, "free_agents", None),
                       getattr(main_league, "draft_prospects", None),
                       fantasy_draft=bool(
                           getattr(self, "fantasy_draft_mode", False)))
        except Exception as _e_perc:
            debug_print(f"generation perceived pricing FAILED: "
                        f"{_e_perc}")

        # PD-09: deal personality/ambition for the whole generated
        # pool (established players bypass draft-prospect dealing).
        try:
            import player_decision as _pd_identity
            _pd_identity.seed_league_identity_fields(main_league)
        except Exception as _e_identity:
            debug_print(f"identity seeding FAILED: {_e_identity}")

        return main_league

    @classmethod
    def _crown_league_stars(cls, league) -> None:
        """Give the top of a new league some height.

        Fresh leagues topped out at 90-92 with nobody at 95+. The best
        three now read 92-94, and most leagues open with one generational
        skater in his prime at 95-96 (Caleb, 2026-12-31). Only players
        already at the top move, so the 90+ and 85+ counts stay as tuned.
        """
        import random as _random
        import zlib
        from game_classes import PlayerPosition
        import potential_bands
        pool = sorted(
            (p for t in league.teams for p in (t.roster or [])
             if t.league_name == "National Hockey League"
             and 21 <= p.age <= 31 and p.overall_rating() >= 88),
            key=lambda p: -p.overall_rating())
        # Own stream: nothing else in the generated league shifts.
        rng = _random.Random(zlib.crc32(
            "|".join(p.full_name for p in pool).encode()))
        skaters = [p for p in pool if p.age <= 28
                   and p.primary_position != PlayerPosition.GOALIE]
        if skaters and rng.random() < LEAGUE_GENERATIONAL_CHANCE:
            star = skaters[0]
            pool.remove(star)
            target = rng.randint(95, 96)
            cls._scale_player_to_overall(star, target)
            # That helper stops every attribute at 96, a point or so short.
            while int(star.overall_rating()) < target:
                for attr in star._ovr_attributes():
                    setattr(star, attr, min(99, getattr(star, attr) + 1))
            star.generational = True
            star.potential_grade = star.true_potential_grade = "A+"
            star.potential = star.peak_rating = rng.randint(97, 99)
            potential_bands.seed_band(star, force=True)
        for star, target in zip(pool, (94, 93, 92)):
            if star.overall_rating() < target:
                cls._scale_player_to_overall(star, target)
                potential_bands.seed_band(star, force=True)

    @staticmethod
    def _scale_player_to_overall(player, target: int) -> None:
        """Scale a player's overall toward `target` (R3 helper).

        Multiplies EVERY attribute feeding overall_rating() for the
        player's position group (plus the quality flavor attrs) by
        target/current. A partial-attribute scaling would not move the
        overall with the fixed quality dial, since the untouched inputs
        would hold it up.

        The proportional step truncates (int), which can leave the
        overall a point short of the target (e.g. 94 -> 95); the nudge
        loop then verifies the actual overall and bumps attributes until
        the target is REALLY reached (bounded; attrs cap at 100). Callers
        that count promotions must still verify the final overall.
        """
        from game_classes import PlayerPosition as _PP
        _ovr = max(1, int(player.overall_rating()))
        if _ovr == target:
            return
        _group = ("goalie" if player.primary_position == _PP.GOALIE
                  else "skater")
        _seen = set()
        _attrs = []
        for _attr in _R3_QUALITY_ATTRS[_group] + _R3_QUALITY_ATTRS_FLAVOR:
            if _attr not in _seen:
                _seen.add(_attr)
                _attrs.append(_attr)

        def _num(_a):
            _v = getattr(player, _a, None)
            if isinstance(_v, bool) or not isinstance(_v, (int, float)):
                return None
            return _v

        _scale = target / _ovr
        for _attr in _attrs:
            _v = _num(_attr)
            if _v is None:
                continue
            # Generation hard cap 96 (Lane C): scaling a player up to
            # a target must not re-deal the multiple-100s card.
            setattr(player, _attr, max(1, min(96, int(_v * _scale))))
        # Verify and nudge: truncation can strand the overall a point
        # short (Copilot R3 review). Bounded; a player already at all-100
        # is at overall 100 >= target by construction.
        for _ in range(10):
            if int(player.overall_rating()) >= target:
                break
            for _attr in _attrs:
                _v = _num(_attr)
                if _v is None or _v >= 96:
                    continue
                setattr(player, _attr, int(_v) + 1)
        # A rescaled veteran's dealt grade is stale (rarity
        # normalization scaled 90+ A+ stars down to 84-89 and left
        # the A+ on the card -- the fantasy-board defect). Re-deal
        # the age-aware ceiling band at the new overall and reseed
        # the potential band on it. Under-27 upside is untouched:
        # their grade is a projection, not a ceiling read.
        try:
            _age = int(getattr(player, "age", 0) or 0)
            if _age >= 27:
                from scouting_profiles import veteran_ceiling_grade
                _grade = veteran_ceiling_grade(
                    _age, int(player.overall_rating()),
                    goalie=(_group == "goalie"))
                player.potential_grade = _grade
                player.true_potential_grade = _grade
                import potential_bands as _pb_scale
                _pb_scale.seed_band(player, force=True)
        except Exception:
            pass  # grade stays; never break generation on this
    
    # Two roster salary-share curves for a 23-man NHL roster, largest to
    # smallest, blended per club by payroll target (see
    # _generate_cap_targeted_roster):
    # - _HEAVY_SHARES: star-heavy top end. Capped-out contenders carry
    #   this shape -- they are capped out BECAUSE they pay $12M+ talent.
    # - _FLAT_SHARES: flatter distribution. Cap-flush clubs get this --
    #   a team with $18M in space does not have a McDavid; its best
    #   player is a very good ~$8M piece, and the money spreads into
    #   depth. Both normalized to sum to 1.0 at use time.
    _HEAVY_SHARES = (
        0.125, 0.098, 0.088, 0.080, 0.072, 0.066, 0.060, 0.055,
        0.050, 0.046, 0.042, 0.038, 0.035, 0.032, 0.030, 0.028,
        0.025, 0.022, 0.020, 0.018, 0.015, 0.012, 0.006,
    )
    _FLAT_SHARES = (
        0.095, 0.085, 0.078, 0.072, 0.066, 0.061, 0.056, 0.052,
        0.048, 0.044, 0.041, 0.038, 0.035, 0.032, 0.030, 0.028,
        0.026, 0.024, 0.022, 0.020, 0.017, 0.014, 0.010,
    )
    # Payroll-target range the blend interpolates across: ~$82M (fully
    # flat -- the most cap-flush clubs) to ~$103.5M (fully star-heavy --
    # the capped-out contenders).
    _BLEND_LO = 82_000_000
    _BLEND_HI = 103_500_000

    _qm_salary_calib = None  # lazily calibrated [(median_salary, qm)]

    def _calibrate_quality(self):
        """Measure the median overall each quality_modifier produces,
        expressed as the gate salary that overall would command.

        Maps slot share (a public role-tier dial) -> quality so roster
        generation can aim TALENT at roster-shape quotas. Lane-C
        second pass: calibration reads candidate overall only, never
        a candidate contract salary -- day-one pay is priced later
        from perceived value (salary_cap_system), so no truth-priced
        salary feeds the quality aim. Calibrated once per generator
        with veteran-age players; piecewise-linear inversion at use.
        """
        from types import SimpleNamespace as _NS
        from player_generator import PlayerGenerator as _PG

        class _UnitRng:
            def uniform(self, a, b):
                return 1.0
            def random(self):
                return 0.99
            def choice(self, seq):
                return seq[0]

        pts = []
        for qm in (0.55, 0.75, 0.95, 1.15, 1.35, 1.55):
            ovrs = []
            for _ in range(24):
                p = self._create_enhanced_player(random.randint(26, 31),
                                                 PlayerPosition.CENTER, qm)
                ovrs.append(float(p.overall_rating()))
            ovrs.sort()
            if ovrs:
                med = ovrs[len(ovrs) // 2]
                sal, _y, _t, _a = _PG().determine_contract_info(
                    _NS(age=28), "NHL_DEPTH", pricing_overall=med,
                    rng=_UnitRng())
                pts.append((sal, qm))
        pts.sort()
        return pts

    def _quality_for_salary(self, salary: float) -> float:
        """quality_modifier expected to produce ~salary, by calibration."""
        if self._qm_salary_calib is None:
            self._qm_salary_calib = self._calibrate_quality()
        pts = self._qm_salary_calib or []
        if not pts:
            return 1.0
        if salary <= pts[0][0]:
            return 0.55
        if salary >= pts[-1][0]:
            return 1.70
        for (s0, q0), (s1, q1) in zip(pts, pts[1:]):
            if s0 <= salary <= s1:
                f = (salary - s0) / (s1 - s0) if s1 > s0 else 0.0
                return q0 + f * (q1 - q0)
        return 1.0

    @staticmethod
    def _slot_age_kind(target_sal: float) -> str:
        """Age cohort for one roster slot, drawn ONCE per slot.

        Drawing per attempt let salary-fit selection erase the young
        and old tails (an ELC kid and a 36yo veteran both miss a
        $1.2M slot target by more than a prime-age regular), so the
        first census pass still had almost nobody under 24 or 35+.
        """
        if target_sal >= 5_000_000:
            return "prime"
        if target_sal >= 2_000_000:
            _r = random.random()
            return "young" if _r < 0.18 else (
                "veteran" if _r < 0.33 else "prime")
        return "young" if random.random() < 0.35 else "veteran"

    @staticmethod
    def _roll_slot_age(target_sal: float, kind: str = "prime") -> int:
        """Weighted age for a cap-targeted roster slot (see caller)."""
        if kind == "young":
            return random.choices(range(19, 27),
                                  weights=[2, 6, 11, 13, 11, 8, 5, 3])[0]
        if kind == "veteran":
            return random.choices(range(27, 41),
                                  weights=[5, 8, 11, 12, 12, 11, 10, 9,
                                           7, 5, 4, 2, 1, 1])[0]
        if target_sal >= 5_000_000:
            return random.choices(
                range(24, 37),
                weights=[3, 6, 10, 13, 14, 13, 11, 9, 7, 6, 5, 4, 3])[0]
        return random.choices(
            range(23, 37),
            weights=[5, 9, 12, 13, 13, 12, 10, 8, 6, 4, 3, 2, 1, 1])[0]

    @staticmethod
    def _roll_bucket_age(profile: str) -> int:
        """Age curve by org bucket (beta11 lane C).

        The old veteran/young coin flip made the prospects bucket
        median-age 28-29 with 35+ 'prospects', and AHL rosters
        median 28-29. Real AHL rosters median ~24-25 with a veteran
        tail; signed prospects are 18-23.
        """
        if profile == "prospects":
            return random.choices(range(18, 24),
                                  weights=[8, 14, 16, 14, 9, 5])[0]
        if profile == "ahl":
            return random.choices(
                range(20, 36),
                weights=[10, 16, 18, 16, 13, 10, 8, 6, 5, 4, 3, 2,
                         1, 1, 1, 1])[0]
        if profile == "nhl":
            return random.choices(
                range(19, 40),
                weights=[1, 3, 6, 9, 12, 14, 15, 15, 14, 13, 11, 9,
                         7, 5, 4, 3, 2, 1, 1, 1, 1])[0]
        # Non-NHL pro rosters: prime-heavy, long veteran tail.
        return random.choices(
            range(19, 40),
            weights=[2, 4, 7, 10, 12, 13, 13, 12, 11, 10, 8, 7, 5,
                     4, 3, 2, 1, 1, 1, 1, 1])[0]

    def _generate_cap_targeted_roster(self, team: Team):
        """Generate a 23-man NHL roster tracking the club's payroll target.

        Day-one cap situations: the target is cap - seeded dead cap -
        the club's real 2026-27 projected room (real_cap_data). Each pick
        aims at its share of the remaining budget, so the roster shape
        mimics a real club (stars up top, cheap depth at the bottom) and
        the total lands near the target. Star concentration follows the
        money: high-payroll clubs blend toward the star-heavy curve
        (that's why they're capped out), low-payroll clubs toward the
        flat curve (cap space means no $13M superstar on the roster).
        Contracts come from the same 2026-market gates as everywhere
        else; the loop self-corrects when the dice come in hot or cold.
        Returns None if no target could be computed (caller falls back
        to the classic path).

        Fantasy-draft starts use this too: skipping it left the draft
        pool on classic-path contracts (~$30M/team payrolls vs a $78M
        floor -- every club day-1 floor-blocked after the draft).
        Cap-shaped pool = real salary scale to redistribute; the
        even playing field comes from the snake order, not from
        unshaped contracts. Dead-cap seeding is still skipped for
        fantasy starts in game_manager.
        """
        try:
            import real_cap_data as _rcd
            from salary_cap_system import DEFAULT_CAP as _CAP
            key = _rcd._team_key(team)
            target = (_CAP - _rcd.total_dead_cap(key)
                      - _rcd.target_cap_room(key))
        except Exception:
            return None

        # Roster shape variance (beta11 lane C): every club used to be
        # exactly 4C/4LW/4RW/4LD/4RD/3G. Real 23-man rosters are mostly
        # 13F/8D/2G or 14F/7D/2G, some carry a third goalie. Minimums
        # stay line-safe (4 per forward slot, 3 per defence side).
        _F = [PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
              PlayerPosition.RIGHT_WING]
        _D = [PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE]
        _counts = {p: 4 for p in _F}
        _counts.update({p: 4 for p in _D})
        _shape = random.choices(
            ["13F8D2G", "14F7D2G", "12F8D3G", "13F7D3G"],
            # PD-08 residual: 20% three-goalie rosters (6-11 clubs)
            # vs ~3 real clubs; 3G is now an 8% tail.
            weights=[52, 40, 5, 3])[0]
        _goalies = 3 if _shape.endswith("3G") else 2
        if "7D" in _shape:
            _counts[random.choice(_D)] = 3
        _extras = 23 - _goalies - sum(_counts.values())
        for _p in random.sample(_F, _extras) if _extras else []:
            _counts[_p] += 1
        positions = [p for p, n in _counts.items() for _ in range(n)]
        positions += [PlayerPosition.GOALIE] * _goalies
        # GEN-INFLATION TUNE (2026-12-24): shuffle which position holds
        # which salary slot. The fixed cycle put forwards in every
        # premium/franchise slot and D/G always under the tier cap --
        # fresh leagues dealt 90+ to 34-41 forwards and ZERO
        # defencemen/goalies (soak saves: D 90+ = 0 in every season).
        # Real clubs' top-paid player is sometimes a D or a goalie.
        random.shuffle(positions)
        # Blend flat <-> star-heavy by payroll target.
        _t = (target - self._BLEND_LO) / (self._BLEND_HI - self._BLEND_LO)
        _t = max(0.0, min(1.0, _t))
        shares = [f + _t * (h - f) for f, h in
                  zip(self._FLAT_SHARES, self._HEAVY_SHARES)][:len(positions)]
        total_share = sum(shares) or 1.0
        shares = [s / total_share for s in shares]

        players = []
        committed = 0
        for i, pos in enumerate(positions):
            share_left = sum(shares[i:])
            budget_left = target - committed
            if share_left > 0:
                target_sal = shares[i] / share_left * budget_left
            else:
                target_sal = budget_left
            target_sal = max(775_000, min(21_000_000, target_sal))
            # Tier-consistent dice: the shared contract gates are tiered
            # on overall (90+ superstar money, 85+ premium since the
            # 2026-12-24 gen-inflation tune), so one lucky
            # 90 on an $8M slot would sign for $16M+ and break the club's
            # shape -- a cap-flush team must never roll a McDavid. Age
            # follows the money (stars are veterans, depth is young, and
            # cheap slots can land ELC talent like real clubs); the aim
            # steers toward the slot and tier-crossers are re-rolled.
            # A slot paying less than premium money must not roll premium
            # talent (and premium slots must not roll a superstar): the
            # tiered gates would pay them far above the slot and hand a
            # cap-flush club a McDavid. ELC-age slots are exempt -- the
            # entry-level scale caps their pay whatever they roll.
            # Age follows the money, with a real veteran tail
            # (beta11 lane C: nobody was 35+, cheap slots were all
            # teenagers). Expensive slots peak late-20s with a few
            # 34-36yo stars; cheap slots split between ELC kids and
            # the 29-38yo depth veterans real clubs carry on short
            # money. _roll_slot_age returns (lo, hi) bounds only for
            # the fallback path; the draw itself is weighted.
            if target_sal >= 5_000_000:
                age_lo, age_hi = 24, 36
            elif target_sal >= 2_000_000:
                age_lo, age_hi = 21, 36
            else:
                age_lo, age_hi = 19, 39
            # GEN-INFLATION TUNE (2026-12-24): tier caps shifted -5 with
            # the salary gates. Sub-$9M slots cap at 84 (no star on a
            # non-star slot -- this is what dealt 85+ to 216-228 players
            # league-wide), $9-12M premium slots land 85-89, and only a
            # drawn $12M+ franchise slot may reach 90+ (a handful
            # league-wide; rarity normalization quotas are the backstop).
            if target_sal < 9_000_000:
                # Salary-tier caps (beta11 lane C): a flat 84 cap let
                # cheap/mid slots stack the 80-84 band (80+ count
                # 214-227 -> 263 once age tails were restored).
                # Pay bands map to rating bands like real rosters.
                tier_cap = (78 if target_sal < 2_000_000 else
                            81 if target_sal < 5_000_000 else 83)
                _generational_draw = False
            elif target_sal < 12_000_000:
                tier_cap = 89
                _generational_draw = False
            else:
                _generational_draw = random.random() < _R3_GENERATIONAL_SHARE
                tier_cap = 100 if _generational_draw else 89
            # Franchise premium: a capped-out club's #1 pick is where the
            # $15M+ deals live in real life (Makar $20.4M, Celebrini
            # $18.8M). The fatter slot plus an open superstar tier lets
            # the dice land a true franchise player; the loop's
            # self-correction keeps the payroll on target either way.
            if i == 0 and _t >= 0.85:
                target_sal *= 1.15
                if random.random() < _R3_GENERATIONAL_SHARE:
                    _generational_draw = True
                    tier_cap = 100
            best, best_miss = None, None
            qm = self._quality_for_salary(target_sal)
            if _generational_draw:
                # Franchise slot: hot dice until one lands a true 90+
                # (2026-12-24: was 95+; 95+ is now capped at 2 league-wide
                # by rarity normalization, excess scaled to 94). Peak ages
                # only. Salary fit is secondary here: the payroll
                # self-corrects on later slots and the compliance
                # backstop protects the cap.
                for _ga in range(15):
                    _gc = self._create_enhanced_player(
                        random.choices(range(23, 33),
                                       weights=[2,4,7,10,12,12,11,9,6,4])[0],
                        pos, 1.70)
                    _go = _gc.overall_rating()
                    if _go >= 90:
                        best = _gc
                        break
                    if best is None or _go > best.overall_rating():
                        best = _gc
                players.append(best)
                # Charge the planned slot share, never the player's
                # contract salary (lane-C second pass: salary is
                # priced perceived after assembly; it must not feed
                # back into later slots' talent aim).
                committed += int(target_sal)
                continue
            if tier_cap == 89 and target_sal >= 9_000_000:
                # Premium slot (2026-12-24: window was 90-94, now 85-89).
                # Talent quota only: first 85-89 roll wins. Lane-C
                # second pass removed closest-salary-fit selection --
                # pay is priced perceived after assembly and must not
                # select who fills the slot. Peak ages only.
                _best90 = None
                _best_sub, _best_sub_d = None, None
                for _pa in range(20):
                    _pc = self._create_enhanced_player(
                        random.choices(range(24, 34),
                                       weights=[3,6,10,12,12,11,10,8,5,3])[0],
                        pos,
                        max(0.50, min(1.70,
                                      qm * random.uniform(0.97, 1.03))))
                    _po = _pc.overall_rating()
                    if 85 <= _po <= 89:
                        _best90 = _pc
                        break
                    else:
                        # Steer toward the 85-89 window; track the
                        # closest miss as a fallback.
                        if _po < 85:
                            qm = min(1.70, qm * 1.05)
                        else:
                            qm *= 0.96
                        _d = abs(_po - 87)
                        if _best_sub is None or _d < _best_sub_d:
                            _best_sub, _best_sub_d = _pc, _d
                best = _best90 if _best90 is not None else _best_sub
                players.append(best)
                committed += int(target_sal)
                continue
            _age_kind = self._slot_age_kind(target_sal)
            age = self._roll_slot_age(target_sal, _age_kind)
            # Lane-C second pass: first tier-legal roll at calibrated
            # quality for every age kind. Best-of-12 salary-fit
            # selection + salary steering are gone -- they selected
            # sealed truth to match a truth-priced salary, which is
            # exactly the side channel the census measured. The slot
            # share now aims talent shape only; pay is priced from
            # perceived value after assembly.
            # Talent-aim calibration: salary-fit steering used to heat
            # the dial until pay fit the slot, and underspent slots
            # inflated later shares -- together they aimed mid/depth
            # talent ~45% above the slot's nominal salary share.
            # Aim the dial there directly (public slot share only).
            qm = self._quality_for_salary(target_sal * 1.45)
            for attempt in range(12):
                q = max(0.50, min(1.70, qm * random.uniform(0.96, 1.04)))
                if _age_kind == "young":
                    q *= 0.84
                elif _age_kind == "veteran":
                    q *= 0.87
                cand = self._create_enhanced_player(age, pos, q)
                if age > 22 and cand.overall_rating() > tier_cap:
                    # Tier-crossing: this quality runs too hot for the
                    # slot's talent quota -- cool the aim and re-roll.
                    qm *= 0.94
                    continue
                best = cand
                break
            if best is None:
                # Fallback: respect tier_cap even here. Generate with reduced
                # quality until under cap (max 20 attempts).
                for _fb in range(20):
                    _c = self._create_enhanced_player(
                        age, pos,
                        max(0.50, min(1.70, qm * 0.90)))
                    if _c.overall_rating() <= tier_cap:
                        best = _c
                        break
                if best is None:
                    # Last resort: take the last candidate and force-scale
                    # down. R3: scale EVERY overall input (helper), not the
                    # old 17-attr subset -- a partial scaling would not
                    # move the overall with the fixed quality dial.
                    best = _c
                    if best.overall_rating() > tier_cap:
                        self._scale_player_to_overall(best, tier_cap)
            players.append(best)
            # Charge the planned slot share (see franchise slot note):
            # contract salary never feeds the talent aim.
            committed += int(target_sal)
        return players

    @staticmethod
    def _enforce_nhl_cap_compliance(teams) -> None:
        """Re-run day-one cap backstop over NHL clubs (Dec24 port)."""
        nhl = [t for t in (teams or [])
               if getattr(t, 'league_name', '') == "National Hockey League"]
        if nhl:
            DatabaseGenerator.__new__(DatabaseGenerator)._apply_day_one_cap_situations(nhl)

    def _apply_day_one_cap_situations(self, nhl_teams: List[Team]) -> None:
        """Reshape day-one NHL payrolls toward real 2026-27 cap situations.

        Each club gets a payroll target (cap - seeded dead cap - real
        projected room, via real_cap_data), and each roster is generated
        closed-loop against its own target with a star-concentration
        shape that follows the money: capped-out contenders (Vegas,
        Toronto, Edmonton...) are top-heavy because they pay $12M+
        talent, while cap-flush clubs (Detroit, Seattle, Vancouver...)
        are flat -- no McDavid on a team with $18M in space -- and hold
        room to weaponize. Deliberately no cross-team swaps: moving an
        expensive star to an under-target club would hand flat teams
        superstars and destroy the shape. A proportional scale-down
        backstops any club still over the cap afterwards: no team may
        start in violation.
        """
        try:
            import real_cap_data as _rcd
            from salary_cap_system import DEFAULT_CAP as _CAP
        except Exception:
            return
        if not nhl_teams:
            return

        def _sal(p) -> int:
            return int(getattr(getattr(p, "contract", None), "salary", 0) or 0)

        def _payroll(team) -> int:
            return sum(_sal(p) for p in (getattr(team, "roster", None) or []))

        # Hard compliance safety net (same rule as the classic path).
        # Measured on the TRUE cap charge -- active roster + minor-league
        # burial + real seeded dead cap -- so a club can't slip over via
        # buried one-way money in the minors.
        try:
            from salary_cap_system import roster_cap_charge as _rcc
            from salary_cap_system import dead_cap_charge as _dead_charge
        except Exception:
            _rcc = None
            _dead_charge = None
        for team in nhl_teams:
            # TRUE dead charge on the club (seeded/in-game), not the
            # real-life table: fantasy / no-penalty starts have no
            # seeded dead, and camp can add in-game dead. The table
            # both phantom-scaled clean starts and missed real dead.
            dead = (int(_dead_charge(team) or 0) if _dead_charge
                    else _rcd.total_dead_cap(_rcd._team_key(team)))
            cap = int(getattr(team, "salary_cap", _CAP) or _CAP)
            cap_target = cap - 500_000  # max allowed total charge
            roster = list(getattr(team, "roster", None) or [])
            # Scale buried one-way AHL money too: roster-only scaling
            # could not reach the target when burial/IR charges held
            # a 21-man roster $125K over the cap.
            _scalable = roster + [
                p for p in (getattr(team, "ahl_roster", None) or [])
                if getattr(p, "contract", None) is not None
                and not getattr(p.contract, "two_way", False)
                and _sal(p) > 775_000]
            for _ in range(20):
                pay = ((_rcc(team) if _rcc else _payroll(team)) + dead)
                if pay <= cap_target or cap_target <= 0:
                    break
                scale = (cap_target - dead) / max(1, pay - dead)
                if scale >= 1.0:
                    break
                for p in _scalable:
                    c = getattr(p, "contract", None)
                    if c is not None and c.salary > 775_000:
                        c.salary = max(775_000,
                                       int(c.salary * scale // 25000 * 25000))
            # Floor backstop (beta11 lane C): ELC/veteran bargain
            # slots can leave a flat club under the $78M floor. Real
            # floor clubs overpay their non-ELC depth to get legal --
            # scale those deals up (ELC scale is CBA-capped, untouched)
            # to floor + cushion. No club starts in violation either way.
            # The floor is THIS club's floor (explicit pack floor, else
            # cap-derived): the fixed $78M NHL floor lifted every
            # universe-pack club (cap $60M, floor $37.2M) to $79.5M
            # payroll -- $19M over its own cap, advance blocked day one
            # (PD-11 film proof, 2026-12-30).
            try:
                from salary_cap_system import (
                    salary_floor_for_team as _floor_for)
                _FLOOR = int(_floor_for(team) or 0)
            except Exception:
                _FLOOR = 78_000_000
            # Never lift payroll past the ceiling target: a floor at
            # or above the cap has no legal payroll to lift toward.
            _FLOOR = min(_FLOOR, max(0, cap_target - 1_500_000))
            for _ in range(10):
                # Both the true cap charge and the visible roster
                # payroll must clear the floor (dead money alone
                # left one club showing a $76M roster payroll).
                _short = max(
                    _FLOOR + 1_500_000 - _payroll(team),
                    _FLOOR + 1_500_000
                    - ((_rcc(team) if _rcc else _payroll(team)) + dead))
                if _short <= 0:
                    break
                _liftable = [p for p in roster
                             if getattr(p, "contract", None) is not None
                             and p.contract.salary > 1_100_000]
                _base = sum(p.contract.salary for p in _liftable)
                if not _liftable or _base <= 0:
                    break
                scale = 1.0 + (_short / _base)
                try:
                    from salary_cap_system import (
                        generation_band_ceiling as _band,
                        generation_pricing_overall as _pricing)
                except Exception:
                    _band = _pricing = None
                for p in _liftable:
                    c = p.contract
                    # Never lift a deal past its perceived band
                    # (+25%): the $20.5M flat ceiling minted star
                    # money for depth on floor clubs.
                    ceil = 17_500_000
                    if _band is not None and _pricing is not None:
                        ceil = min(ceil, int(_band(_pricing(p), p) * 1.25))
                    ceil = max(ceil, c.salary)
                    c.salary = min(ceil,
                                   int(c.salary * scale // 25000 * 25000))

    def _link_family_members(self, league):
        """Link family members across the league.

        Players sharing a RARE surname (2-4 league-wide, so no 'Smith
        brothers' false positives from common names) are family in the
        game world -- the Staals/Hughes treatment. Links are mutual and
        their relationships start warm; the monthly relationship engine
        takes it from there.
        """
        try:
            pool = []
            for team in getattr(league, 'teams', []) or []:
                pool.extend(getattr(team, 'roster', []) or [])
            pool.extend(getattr(league, 'free_agents', []) or [])
            # Draft prospects too -- brothers in the same draft class
            # (the Hughes/Staal treatment) are exactly this flavor.
            pool.extend(getattr(league, 'draft_prospects', []) or [])

            by_surname = {}
            for p in pool:
                sn = (getattr(p, 'last_name', '') or '').strip()
                if sn:
                    by_surname.setdefault(sn, []).append(p)

            for surname, members in by_surname.items():
                if not 2 <= len(members) <= 4:
                    continue
                if any(len(getattr(m, 'family_ids', None) or []) >= 2 for m in members):
                    continue  # already spoken for -- keep families small
                ids = [m.id for m in members]
                for m in members:
                    fam = getattr(m, 'family_ids', None)
                    if fam is None:
                        m.family_ids = fam = []
                    for oid in ids:
                        if oid != m.id and oid not in fam:
                            fam.append(oid)
                    # Brothers start close.
                    rels = getattr(m, 'relationships', None)
                    if rels is None:
                        m.relationships = rels = {}
                    for oid in ids:
                        if oid != m.id:
                            rels[oid] = max(rels.get(oid, 0), 80)
        except Exception:
            pass  # family linking is flavor -- never break generation

    def _generate_team_staff(self, teams):
        """Generate coaching staff and management for all teams."""
        from game_classes import Staff, StaffRole, default_staff_budget

        staff_positions = list(TEAM_STAFF_TEMPLATE)

        first_names = [
            "Adam", "Alex", "Andrew", "Anthony", "Brian", "Bruce", "Carl", "Chris", "Craig", "Dan",
            "Dave", "David", "Doug", "Eric", "Frank", "Gary", "Glen", "Greg", "Jack", "James",
            "Jeff", "Jim", "Joe", "John", "Ken", "Kevin", "Larry", "Mark", "Matt", "Mike",
            "Paul", "Peter", "Rick", "Rob", "Ron", "Scott", "Steve", "Tim", "Todd", "Tom"
        ]

        last_names = [
            "Anderson", "Brown", "Clark", "Davis", "Evans", "Garcia", "Harris", "Johnson", "Jones",
            "Lee", "Lewis", "Martin", "Miller", "Moore", "Robinson", "Rodriguez", "Smith", "Taylor",
            "Thomas", "Thompson", "White", "Williams", "Wilson", "Young", "Adams", "Baker", "Campbell",
            "Carter", "Collins", "Cooper", "Edwards", "Green", "Hall", "Hill", "Jackson", "King",
            "Lopez", "Mitchell", "Nelson", "Parker", "Perez", "Phillips", "Roberts", "Turner", "Walker"
        ]

        # Minor-league staff: every club's AHL affiliate gets a bench
        # boss, two assistants, and a GM running the farm. They count
        # against the staff budget and can only be approached by other
        # clubs in the offseason (real-world rule).
        # Hub-footage lane C: the farm bench boss is an ASSOCIATE coach
        # (assignment="ahl"), never a second HEAD_COACH -- a club has
        # exactly one head coach, and every org chart / unique-role
        # guard in the game reads role, not assignment. Consumers that
        # need the farm boss look for associate+ahl
        # (reputation_system._ahl_coach_of).
        # Same rule for the front office (hub cycle 1, staff screen
        # showed GENERAL MANAGER (2)): the farm GM is an ASSISTANT
        # general manager (assignment="ahl"), never a second
        # GENERAL_MANAGER. Consumers look for AGM+ahl
        # (reputation_system._ahl_gm_of).
        # AHL salaries are tiered by role (farm pay runs well below NHL
        # equivalents) so the full org fits the small-market staff budget.
        ahl_positions = [
            (StaffRole.ASSOCIATE_COACH, 1, 200_000),
            (StaffRole.ASSISTANT_COACH, 2, 120_000),
            (StaffRole.GOALIE_COACH, 1, 110_000),
            (StaffRole.ASSISTANT_GENERAL_MANAGER, 1, 150_000),
        ]

        # AHL Team objects (separate from NHL clubs): the real AHL staff
        # lives on the parent NHL club with assignment="ahl" (see
        # ahl_league.py). These teams get a skeleton staff so no UI
        # breaks on an empty list, but not the full NHL template.
        # (Muck 2026-10-02: every team starts with the correct amount.)
        ahl_team_positions = [
            (StaffRole.HEAD_COACH, 1, 180_000),
            (StaffRole.ASSISTANT_COACH, 1, 100_000),
            (StaffRole.GENERAL_MANAGER, 1, 130_000),
        ]

        # Other leagues (European, ECHL, etc.): basic staff only.
        other_league_positions = [
            (StaffRole.HEAD_COACH, 1, 150_000),
            (StaffRole.ASSISTANT_COACH, 1, 80_000),
            (StaffRole.GENERAL_MANAGER, 1, 120_000),
        ]

        for team in teams:
            debug_print(f"Generating staff for {team.team_name}...")
            # League-wide staff budget, tiered by market size.
            team.staff_budget = default_staff_budget(team.team_name)

            league_name = getattr(team, "league_name", "") or ""
            is_nhl = league_name == "National Hockey League"
            is_ahl = league_name == "American Hockey League"

            if is_nhl:
                # NHL clubs: full 27-role template + 4 AHL affiliate staff.
                positions = staff_positions
                ahl_extra = ahl_positions
            elif is_ahl:
                # AHL Team objects: skeleton staff only. The real AHL
                # coaches/GM live on the parent NHL club.
                positions = ahl_team_positions
                ahl_extra = []
            else:
                # Other leagues: basic staff.
                positions = other_league_positions
                ahl_extra = []

            for role, count, salary in positions:
                for _ in range(count):
                    first_name = random.choice(first_names)
                    last_name = random.choice(last_names)

                    # Salary is role base x rating factor, no noise:
                    # pay order inside a role is rating order (a 54
                    # never out-earns a 73). Experience is capped by
                    # age (<= age-22) at construction.
                    age = random.randint(35, 65)
                    staff_member = Staff(
                        first_name=first_name,
                        last_name=last_name,
                        role=role,
                        age=age,
                        experience=random.randint(
                            1, min(20, max(1, age - 22))),
                        assignment="ahl" if is_ahl else "nhl",
                    )
                    staff_member.salary = staff_salary_for(
                        role, staff_member.overall_rating, base=salary)

                    # Add to team staff
                    team.staff.append(staff_member)

            for role, count, salary in ahl_extra:
                for _ in range(count):
                    first_name = random.choice(first_names)
                    last_name = random.choice(last_names)

                    # AHL affiliate staff: assignment="ahl" so the AHL
                    # system finds them on the parent NHL club. Farm
                    # base, same rating factor (monotonic within
                    # role + assignment).
                    age = random.randint(30, 60)
                    staff_member = Staff(
                        first_name=first_name,
                        last_name=last_name,
                        role=role,
                        age=age,
                        experience=random.randint(
                            1, min(15, max(1, age - 22))),
                        assignment="ahl",
                    )
                    staff_member.salary = staff_salary_for(
                        role, staff_member.overall_rating, base=salary)

                    # Add to team staff
                    team.staff.append(staff_member)

            # The GM out-rates his AGM(s) on every club, farm chair
            # included (split-the-gap repair; salaries rescale with
            # the rating shift so monotonic pay survives it).
            ensure_gm_outrates_agm(team.staff)
    
    def _generate_free_agent_staff(self, count):
        """Generate unemployed staff members available for hiring.

        Staff pool expansion (Muck 2026-10-02): dense + diverse. Every
        hireable role gets real depth so replacing a coach/GM feels like
        a philosophical choice, not a warm body swap.

        Philosophy archetypes drive coherent attribute profiles:
        - Coaches: defensive / offensive / developmental / disciplinarian /
          player_coach / balanced
        - GMs: trader / draft_builder / cap_wizard / win_now / patient / balanced
        Ratings spread across tiers (elite 85-95 / solid 65-84 / project 40-64)
        and ages (young innovators / prime / veteran winners). Never raises.
        """
        from game_classes import Staff, StaffRole

        free_agent_staff = []
        available_roles = list(HIREABLE_STAFF_ROLES)

        first_names = [
            "Adam", "Alex", "Andrew", "Anthony", "Brian", "Bruce", "Carl", "Chris", "Craig", "Dan",
            "Dave", "David", "Doug", "Eric", "Frank", "Gary", "Glen", "Greg", "Jack", "James",
            "Jeff", "Jim", "Joe", "John", "Ken", "Kevin", "Larry", "Mark", "Matt", "Mike",
            "Paul", "Peter", "Rick", "Rob", "Ron", "Scott", "Steve", "Tim", "Todd", "Tom",
            "Barry", "Dale", "Dean", "Don", "Gerard", "Guy", "Jacques", "Joel", "Lindy", "Marc",
            "Michel", "Pascal", "Patrick", "Randy", "Roger", "Stan", "Terry", "Claude", "Alain",
        ]
        last_names = [
            "Anderson", "Brown", "Clark", "Davis", "Evans", "Garcia", "Harris", "Johnson", "Jones",
            "Lee", "Lewis", "Martin", "Miller", "Moore", "Robinson", "Rodriguez", "Smith", "Taylor",
            "Thomas", "Thompson", "White", "Williams", "Wilson", "Young", "Adams", "Baker", "Campbell",
            "Carter", "Collins", "Cooper", "Edwards", "Green", "Hall", "Hill", "Jackson", "King",
            "Lopez", "Mitchell", "Nelson", "Parker", "Perez", "Phillips", "Roberts", "Turner", "Walker",
            "Boudreau", "Carlyle", "Desjardins", "Gallant", "Hakstol", "Hitchcock", "Julien", "Keenan",
            "Laviolette", "MacLean", "Maurice", "McLellan", "Nelson", "Quenneville", "Sutter",
            "Therrien", "Tippett", "Tortorella", "Vigneault", "Bowness", "Brunette", "Cassidy",
        ]

        # Coaching philosophy archetypes: attribute emphases for coherence.
        # Each maps philosophy -> {attr: bonus} applied on top of the tier base.
        COACH_ARCHETYPES = {
            "defensive": {"defensive_coaching": 12, "tactical_knowledge": 8,
                          "level_of_discipline": 8, "attacking_coaching": -6},
            "offensive": {"attacking_coaching": 12, "coaching_forwards": 8,
                          "game_preparation": 6, "defensive_coaching": -6},
            "developmental": {"working_with_youngsters": 14, "player_development": 12,
                              "mental_coaching": 8, "level_of_discipline": -4},
            "disciplinarian": {"level_of_discipline": 14, "discipline": 12,
                               "leadership": 8, "man_management": -8},
            "player_coach": {"man_management": 14, "motivating": 12,
                             "media_handling": 8, "level_of_discipline": -8},
            "balanced": {},
        }
        GM_ARCHETYPES = {
            "trader": {"adaptability": 10, "media_handling": 8, "determination": 6},
            "draft_builder": {"judging_player_potential": 14, "judging_player_ability": 8,
                              "working_with_youngsters": 8},
            "cap_wizard": {"tactical_knowledge": 10, "determination": 8, "adaptability": 6},
            "win_now": {"motivating": 10, "leadership": 8, "media_handling": 8},
            "patient": {"judging_player_potential": 10, "man_management": 8,
                        "determination": 8},
            "balanced": {},
        }

        def _tier_base():
            # Ratings spread: 15% elite, 55% solid, 30% project.
            # (Hub-footage lane C: bases trimmed -- 85-95 elite bases
            # dealt 98-overall free agents once attributes actually
            # followed the tier.)
            r = random.random()
            if r < 0.15:
                return random.randint(82, 92)  # elite: proven winners
            elif r < 0.70:
                return random.randint(62, 81)  # solid: NHL-calibre
            return random.randint(40, 61)  # project: upside or retread

        def _make(role, philosophy=""):
            base = _tier_base()
            # Age/experience cohere with tier: elites skew veteran, projects skew young.
            if base >= 82:
                age = random.randint(48, 70)
                exp = random.randint(15, 30)
            elif base >= 62:
                age = random.randint(38, 60)
                exp = random.randint(8, 22)
            else:
                age = random.randint(30, 48)
                exp = random.randint(3, 12)

            def _attr(bonus=0):
                return max(25, min(97, int(random.gauss(base + bonus, 6))))

            kwargs = dict(
                first_name=random.choice(first_names),
                last_name=random.choice(last_names),
                role=role,
                age=age,
                experience=exp,
            )
            # Apply philosophy archetype bonuses coherently.
            arch = {}
            if role in (StaffRole.HEAD_COACH, StaffRole.ASSOCIATE_COACH,
                        StaffRole.ASSISTANT_COACH, StaffRole.GOALIE_COACH,
                        StaffRole.POWER_PLAY_COACH, StaffRole.PENALTY_KILL_COACH):
                if not philosophy:
                    philosophy = random.choice(list(COACH_ARCHETYPES))
                arch = COACH_ARCHETYPES.get(philosophy, {})
                kwargs["coaching_philosophy"] = philosophy
            elif role == StaffRole.GENERAL_MANAGER:
                if not philosophy:
                    philosophy = random.choice(list(GM_ARCHETYPES))
                arch = GM_ARCHETYPES.get(philosophy, {})
                kwargs["gm_style"] = philosophy

            s = Staff(**kwargs)
            # Deal every attribute around the tier base (hub-footage
            # lane C: _attr/base were computed but never applied, so
            # the FA pool's elite/solid/project tiers existed only in
            # reputation while ratings averaged out to the same
            # 54-67 band as employed staff). Archetype bonuses ride
            # on top of the tier, coherently.
            from game_classes import _STAFF_ATTRS as _SA
            for attr in _SA:
                try:
                    setattr(s, attr, _attr(arch.get(attr, 0)))
                except Exception:
                    pass
            # Reputation tracks tier.
            try:
                s.reputation = max(10, min(95, int(random.gauss(base, 8))))
            except Exception:
                pass
            # Price AFTER the tier re-deal: role base x final rating,
            # same rule as employed staff (the old flat random
            # $75k-$500k default let weak FAs out-earn strong ones).
            try:
                s.salary = staff_salary_for(role, s.overall_rating)
            except Exception:
                pass
            return s

        from game_classes import StaffRole as _SR
        # Per-role depth targets: key positions get real benches.
        depth_targets = {
            _SR.HEAD_COACH: 28,
            _SR.GENERAL_MANAGER: 24,
            _SR.ASSISTANT_COACH: 24,
            _SR.ASSOCIATE_COACH: 18,
            _SR.HEAD_SCOUT: 22,
            _SR.AMATEUR_SCOUT: 26,
            _SR.PROFESSIONAL_SCOUT: 22,
            _SR.EUROPEAN_SCOUT: 16,
            _SR.GOALIE_COACH: 18,
            _SR.POWER_PLAY_COACH: 14,
            _SR.PENALTY_KILL_COACH: 14,
            _SR.ANALYTICS_DIRECTOR: 14,
            _SR.ADVANCE_SCOUT: 12,
            _SR.SKILLS_COACH: 14,
            _SR.VIDEO_COACH: 12,
        }
        for role in available_roles:
            for _ in range(depth_targets.get(role, 8)):
                try:
                    free_agent_staff.append(_make(role))
                except Exception:
                    continue

        # Fill to the cap, weighted toward churn roles.
        weighted = (
            [_SR.HEAD_COACH] * 4 + [_SR.ASSISTANT_COACH] * 4
            + [_SR.ASSOCIATE_COACH] * 3 + [_SR.GOALIE_COACH] * 3
            + [_SR.PROFESSIONAL_SCOUT] * 3 + [_SR.AMATEUR_SCOUT] * 3
            + [_SR.HEAD_SCOUT] * 2 + [_SR.SKILLS_COACH] * 2
            + [_SR.ANALYTICS_DIRECTOR] * 2 + [_SR.GENERAL_MANAGER] * 2
        )
        guard = 0
        while len(free_agent_staff) < count and guard < count * 2:
            guard += 1
            try:
                role = random.choice(weighted or available_roles)
                free_agent_staff.append(_make(role))
            except Exception:
                continue

        return free_agent_staff

    def _generate_overseas_staff(self, count):
        """Generate coaches employed by European clubs (SHL, Liiga, NL, DEL,
        Czech Extraliga). They can be scouted and approached at any time --
        there is no NHL contract to wait out."""
        from game_classes import Staff, StaffRole

        roles = [
            StaffRole.HEAD_COACH,
            StaffRole.ASSISTANT_COACH,
            StaffRole.GOALIE_COACH,
            StaffRole.SKILLS_COACH,
            StaffRole.POWER_PLAY_COACH,
            StaffRole.PENALTY_KILL_COACH,
        ]
        first_names = [
            # Swedish / Finnish
            "Mats", "Lars", "Johan", "Anders", "Henrik", "Niklas", "Petter",
            "Mikko", "Jussi", "Antti", "Juho", "Ville", "Tomi", "Kari",
            # Czech / Slovak / German / Swiss
            "Pavel", "Tomas", "Marek", "Lukas", "Jan", "Martin", "Josef",
            "Marco", "Luca", "Nico", "Stefan", "Ralph", "Uwe", "Dmitri",
            # Russian
            "Alexei", "Sergei", "Igor", "Viktor", "Oleg", "Andrei",
        ]
        last_names = [
            "Lindqvist", "Johansson", "Nilsson", "Bergström",
            "Virtanen", "Korhonen", "Mäkinen", "Nieminen", "Laine",
            "Novak", "Svoboda", "Dvorak", "Horvat", "Müller",
            "Fischer", "Sturm", "Kovalenko", "Sokolov",
        ]
        clubs = [
            "Frölunda HC (SHL)", "Djurgårdens IF (SHL)", "Färjestad BK (SHL)",
            "Tappara (Liiga)", "Kärpät (Liiga)", "HIFK (Liiga)",
            "ZSC Lions (NL)", "SC Bern (NL)", "EHC Biel (NL)",
            "Eisbären Berlin (DEL)", "Adler Mannheim (DEL)",
            "Sparta Praha (Extraliga)", "HC Kometa Brno (Extraliga)",
            "SKA St. Petersburg (KHL)", "CSKA Moscow (KHL)",
        ]
        nationalities = ["Sweden", "Finland", "Czech Republic", "Russia",
                         "Germany", "Switzerland", "Slovakia"]

        overseas = []
        for _ in range(count):
            club = random.choice(clubs)
            age = random.randint(32, 62)
            staff_member = Staff(
                first_name=random.choice(first_names),
                last_name=random.choice(last_names),
                role=random.choice(roles),
                age=age,
                nationality=random.choice(nationalities),
                experience=random.randint(
                    4, max(4, min(22, age - 22))),
                assignment="overseas",
                current_club=club,
            )
            overseas.append(staff_member)
        return overseas
    
    def _generate_league_teams(self, league_info: dict) -> List[Team]:
        """Generate teams for a specific league"""
        teams = []
        country = league_info["country"]
        league_name = league_info["name"]
        
        # Use real team names for NHL and AHL
        if league_name == "National Hockey League":
            team_names = NHL_TEAMS[:league_info["teams"]]
        elif league_name == "American Hockey League":
            team_names = AHL_TEAMS[:league_info["teams"]]
        else:
            # Generate generic teams for other leagues
            if country == "North America":
                cities = EXTENDED_BIRTHPLACES["Canada"][:15] + EXTENDED_BIRTHPLACES["USA"][:15]
            elif country == "Sweden":
                cities = EXTENDED_BIRTHPLACES["Sweden"]
            elif country == "Finland":
                cities = EXTENDED_BIRTHPLACES["Finland"]
            elif country == "Russia":
                cities = EXTENDED_BIRTHPLACES["Russia"]
            elif country == "Czech":
                cities = EXTENDED_BIRTHPLACES["Czech"]
            else:
                cities = EXTENDED_BIRTHPLACES["Other"]
            
            # Generate team names and cities
            team_suffixes = ["Rangers", "Tigers", "Eagles", "Lions", "Bears", "Wolves", "Hawks", "Storm", "Thunder", "Lightning", "Ice", "Fire", "Steel", "Knights", "Warriors"]
            
            team_names = []
            for i in range(league_info["teams"]):
                if i < len(cities):
                    city = cities[i].split(",")[0]  # Remove province/state
                else:
                    city = f"City {i+1}"
                    
                team_name = f"{city} {random.choice(team_suffixes)}"
                team_names.append(team_name)
        
        # Create Team objects
        for team_name in team_names:
            # Extract city from team name
            if " " in team_name:
                city = team_name.split()[0]
            else:
                city = team_name
            
            # Get division and conference for NHL teams
            if league_name == "National Hockey League" and team_name in NHL_TEAM_INFO:
                division = NHL_TEAM_INFO[team_name]["division"]
                conference = NHL_TEAM_INFO[team_name]["conference"]
            else:
                # Default values for non-NHL teams
                division = "Unknown"
                conference = "Unknown"
                
            team = Team(team_name=team_name, city=city, division=division, conference=conference)
            team.league_name = league_info["name"]
            team.league_level = league_info["level"]
            teams.append(team)
        
        return teams
    
    # Real NHL->AHL affiliations (32/32). Index-order pairing previously
    # gave most clubs another club's farm team (AHL rosters read the
    # parent's ahl_roster, so the wrong players showed) and left the
    # last two NHL clubs affiliate-less when the AHL had only 30 teams.
    _AHL_AFFILIATES = {
        "Anaheim Ducks": "San Diego Gulls",
        "Boston Bruins": "Providence Bruins",
        "Buffalo Sabres": "Rochester Americans",
        "Calgary Flames": "Calgary Wranglers",
        "Carolina Hurricanes": "Chicago Wolves",
        "Chicago Blackhawks": "Rockford IceHogs",
        "Colorado Avalanche": "Colorado Eagles",
        "Columbus Blue Jackets": "Cleveland Monsters",
        "Dallas Stars": "Texas Stars",
        "Detroit Red Wings": "Grand Rapids Griffins",
        "Edmonton Oilers": "Bakersfield Condors",
        "Florida Panthers": "Charlotte Checkers",
        "Los Angeles Kings": "Ontario Reign",
        "Minnesota Wild": "Iowa Wild",
        "Montreal Canadiens": "Laval Rocket",
        "Montr\u00e9al Canadiens": "Laval Rocket",
        "Nashville Predators": "Milwaukee Admirals",
        "New Jersey Devils": "Utica Comets",
        "NY Islanders": "Bridgeport Islanders",
        "New York Islanders": "Bridgeport Islanders",
        "NY Rangers": "Hartford Wolf Pack",
        "New York Rangers": "Hartford Wolf Pack",
        "Ottawa Senators": "Belleville Senators",
        "Philadelphia Flyers": "Lehigh Valley Phantoms",
        "Pittsburgh Penguins": "Wilkes-Barre/Scranton Penguins",
        "San Jose Sharks": "San Jose Barracuda",
        "Seattle Kraken": "Coachella Valley Firebirds",
        "St. Louis Blues": "Springfield Thunderbirds",
        "Tampa Bay Lightning": "Syracuse Crunch",
        "Toronto Maple Leafs": "Toronto Marlies",
        "Utah Hockey Club": "Tucson Roadrunners",
        "Utah Mammoth": "Tucson Roadrunners",
        "Vancouver Canucks": "Abbotsford Canucks",
        "Vegas Golden Knights": "Henderson Silver Knights",
        "Washington Capitals": "Hershey Bears",
        "Winnipeg Jets": "Manitoba Moose",
    }

    def _assign_ahl_affiliations(self, nhl_teams: List[Team], ahl_teams: List[Team]):
        """Assign each NHL club its real AHL affiliate (1:1).

        Clubs missing from the map (custom/expansion names) fall back
        to the first unclaimed AHL club, preserving the old behaviour
        for generated leagues.
        """
        by_name = {getattr(t, "team_name", ""): t for t in ahl_teams}
        claimed = set()
        for nhl_team in nhl_teams:
            want = self._AHL_AFFILIATES.get(
                getattr(nhl_team, "team_name", ""))
            ahl_team = by_name.get(want) if want else None
            if ahl_team is not None and id(ahl_team) in claimed:
                ahl_team = None
            if ahl_team is None:
                ahl_team = next(
                    (t for t in ahl_teams if id(t) not in claimed), None)
            if ahl_team is None:
                continue
            claimed.add(id(ahl_team))
            nhl_team.affiliate_team = ahl_team
            ahl_team.parent_team = nhl_team
    
    def _generate_team_roster(self, team: Team, target_size: int) -> List[Player]:
        """Generate a complete roster for a team with 50-player limit"""
        players = []
        
        # Enforce 50-player limit for NHL teams
        max_players = 50 if hasattr(team, 'league_name') and team.league_name == "National Hockey League" else target_size
        actual_target = min(target_size, max_players)
        
        # Professional distribution based on team level
        if hasattr(team, 'league_level'):
            level = team.league_level
        else:
            level = 1
            
        # Adjust player quality based on league level
        quality_modifier = max(0.5, 1.1 - (level * 0.15))
        
        # For NHL teams, distribute between NHL roster (23) and AHL/prospects (27)
        if hasattr(team, 'league_name') and team.league_name == "National Hockey League":
            nhl_roster_size = 23
            # PD-08 AHL slate (lane6): the org floor is 49 (23 NHL +
            # 20 dressable farm + 6 prospects) no matter what
            # players_per_team the size preset dealt. The wizard
            # Small preset (2,000 players / 64 teams = 31 per team)
            # left an 8-man AHL/prospects pool -> farm of 5
            # (3F/2D/0G), and Small with every league selected
            # (17/team) left a farm of 2. Database size shrinks the
            # wider world (FA pool, other leagues), never an NHL
            # club's own farm slate.
            ahl_prospects_size = max(actual_target - nhl_roster_size, 26)

            # Generate NHL roster first -- against this club's real 2026-27
            # payroll target so day-one cap situations mirror real life
            # (falls back to the classic path if no target is available).
            nhl_players = self._generate_cap_targeted_roster(team)
            if nhl_players is None:
                nhl_players = self._generate_players_by_position(nhl_roster_size, quality_modifier * 1.1, team, profile="nhl")
            # Bottom-of-roster floor (beta11 lane C): 31-70 NHL-roster
            # players used to rate under 60 -- AHL-level fillers on a
            # 23-man roster. A real 13th forward / 7th defenceman /
            # backup goalie is a step below the median, not three.
            # Floor at 64-67 after contracts are set, so cheap depth
            # stays cheap (bargain depth is real; 55-OVR NHLers are not).
            for player in nhl_players:
                if player.overall_rating() < 64:
                    self._scale_player_to_overall(
                        player, random.randint(64, 67))
                    _fo = int(player.overall_rating())
                    player.potential = max(int(player.potential or 0), _fo)
                    player.peak_rating = max(int(player.peak_rating or 0), _fo)
                team.add_player(player, "roster", force=True)
                players.append(player)
            
            # Generate AHL/prospects. Gate lane A 2026-12-25: one pool
            # at quality*0.8 (q~0.76) measured fresh AHL mean 45 /
            # p90 52 / max 68 vs NHL mean 73 -- no callup was within
            # 15 pts of replacement level. AHL regulars now generate
            # at q~1.02 (mean ~60, p90 ~69: a real farm team a step
            # below the NHL roster), prospects stay raw at q~0.81.
            # PD-08 residual (AHL slate): 18-man farm bucket
            # (10F/6D/2G) could not dress a 12F/6D/2G lineup.
            # Farm slate is now exactly 20 dressable + 6 prospects
            # (org 49, inside the 50-contract limit).
            _ahl_n = 20 if ahl_prospects_size >= 26 else int(
                ahl_prospects_size * 0.7)
            _ahl_pool = self._generate_players_by_position(
                _ahl_n, quality_modifier * 1.07, team, profile="ahl")
            _prosp_pool = self._generate_players_by_position(
                ahl_prospects_size - _ahl_n,
                quality_modifier * 0.95, team, profile="prospects")
            # Trim the prospect pool back to the pre-split org size
            # (ahl 18 + prospects 6 per club at Small) after a shuffle
            # so the trim is not position-biased. Bucket follows the
            # pool a player was generated for -- the old index split
            # leaked AHL-age veterans into the prospects bucket.
            random.shuffle(_prosp_pool)
            # Goalie pipeline guard (PD-08 residual): the shuffle-trim
            # cut the pool's lone prospect goalie a third of the time,
            # leaving orgs at 4 goalies (2 NHL + 2 AHL, nobody coming).
            # A real org carries 5-6; the prospect goalie survives the
            # trim, skaters absorb it.
            _prosp_pool.sort(
                key=lambda p: p.primary_position != PlayerPosition.GOALIE)
            _prosp_want = 6 if ahl_prospects_size <= 27 \
                else len(_prosp_pool)
            ahl_prospects = ([(p, "ahl") for p in _ahl_pool]
                             + [(p, "prospects")
                                for p in _prosp_pool[:_prosp_want]])
            from player_generator import PlayerGenerator as _PG
            _pg = _PG()
            for player, roster_type in ahl_prospects:
                # Lane C 4th pass (2026-12-27): initial pipeline on
                # the development path. Fresh prospects measured ovr
                # 45.1 at age 20.4 and AHL skaters 58.1 at 24.0 with
                # NO true grades -- ~13 ovr behind where the same
                # displayed grade sits on the cohort development
                # path, so the first five replacement years were a
                # trough no draft class could refill in time (top-6
                # decay starts immediately). Scale young pipeline
                # players UP to a grade/age path floor (displayed
                # grade only -- perceived, fog intact; jitter keeps
                # spread) and deal the hidden true grade the draft
                # generator would have dealt. Veterans untouched.
                try:
                    _age = int(getattr(player, "age", 99) or 99)
                    if _age <= 24:
                        import potential_bands as _pb_pipe
                        _cap = _pb_pipe.grade_cap(
                            getattr(player, "potential_grade", "C"))
                        _gap = {18: 36, 19: 29, 20: 23, 21: 17,
                                22: 12, 23: 9, 24: 7}.get(_age, 7)
                        _target = int(_cap - _gap
                                      + random.randint(-3, 1))
                        if int(player.overall_rating()) < _target:
                            self._scale_player_to_overall(
                                player, max(40, _target))
                        if not getattr(player, "true_potential_grade",
                                       ""):
                            import prospect_development as _pd_pipe
                            _g = str(getattr(
                                player, "potential_grade", "C") or "C")
                            _pd_pipe.seed_true_potential(
                                player,
                                draft_round=2 if _g[:1] in ("A", "B")
                                else 4)
                except Exception:
                    pass
                team.add_player(player, roster_type)
                players.append(player)
                if roster_type == "ahl":
                    # Minor-league deals (two-way), mirroring the classic
                    # population path: one-way NHL money in the minors
                    # would pile up unrealistic burial charges on day one.
                    c = getattr(player, "contract", None)
                    if c is not None:
                        from salary_cap_system import (
                            generation_pricing_overall as _gpo)
                        (sal, yrs, tw, ahl_sal) = _pg.determine_contract_info(
                            player, "AHL_VETERAN",
                            pricing_overall=_gpo(player),
                            rng=random.Random(
                                f"gen-perceived|{player.id}|{player.age}"))
                        c.salary = sal
                        from player_generator import (
                            aged_years_remaining as _aged)
                        c.years_remaining = _aged(yrs, player.age, sal)
                        c.two_way = tw
                        c.ahl_salary = ahl_sal
                        # Minor-leaguers don't carry NHL clauses.
                        c.no_trade_clause = False
                        c.no_movement_clause = False
                        c.modified_ntc_teams = 0
                        c.modified_ntc_approved = False
                        c.ntc_waiver_for = ""
        else:
            # PD-08 residual (AHL slate): players_per_team dealt
            # every AHL affiliate an 87-man duplicate roster (the
            # game slate is the parent club's ahl_roster), bloating
            # the U23/search pool with ~2,800 phantom players.
            # Non-NHL clubs carry a dressable slate only.
            _league = getattr(team, "league_name", "")
            _cap = 23 if _league == "American Hockey League" else 30
            all_players = self._generate_players_by_position(
                min(actual_target, _cap), quality_modifier, team)
            for player in all_players:
                team.add_player(player, "roster", force=True)
                players.append(player)
        
        return players
    
    def _generate_players_by_position(self, target_size: int, quality_modifier: float, team: Team, profile: str = "generic") -> List[Player]:
        """Generate players distributed by position.

        Exact target_size (the old per-position minimums inflated
        small pools), NHL-shaped shares with per-club jitter so no
        two orgs carry identical depth charts, and an age curve per
        bucket (ahl/prospects/nhl/generic -- see _roll_bucket_age).
        Line-safe minimums apply only when the pool is a dressed
        roster (profile nhl/generic at 20+).
        """
        players = []
        _shares = [(PlayerPosition.CENTER, 0.22),
                   (PlayerPosition.LEFT_WING, 0.19),
                   (PlayerPosition.RIGHT_WING, 0.19),
                   (PlayerPosition.LEFT_DEFENSE, 0.16),
                   (PlayerPosition.RIGHT_DEFENSE, 0.16),
                   (PlayerPosition.GOALIE, 0.08)]
        positions_needed = {p: int(target_size * s) for p, s in _shares}
        if profile == "ahl" and target_size == 20:
            # Exact dressable farm slate: 12F/6D/2G, no jitter --
            # share/jitter dealing left 22/32 farms short a forward
            # line (PD-08 AHL slate residual).
            positions_needed = {
                PlayerPosition.CENTER: 4, PlayerPosition.LEFT_WING: 4,
                PlayerPosition.RIGHT_WING: 4,
                PlayerPosition.LEFT_DEFENSE: 3,
                PlayerPosition.RIGHT_DEFENSE: 3,
                PlayerPosition.GOALIE: 2}
            players = []
            for position, count in positions_needed.items():
                for _ in range(count):
                    players.append(self._create_enhanced_player(
                        self._roll_bucket_age(profile), position,
                        quality_modifier))
            return players
        # Largest-remainder fill to the exact size, then jitter:
        # move 1-2 slots between skater positions (goalies stay sane).
        _rem = sorted(_shares,
                      key=lambda ps: target_size * ps[1] - int(target_size * ps[1]),
                      reverse=True)
        _left = target_size - sum(positions_needed.values())
        for p, _s in _rem[:_left]:
            positions_needed[p] += 1
        _skaters = [p for p, _s in _shares if p != PlayerPosition.GOALIE]
        for _ in range(random.randint(0, 2)):
            _from, _to = random.sample(_skaters, 2)
            if positions_needed[_from] > 2:
                positions_needed[_from] -= 1
                positions_needed[_to] += 1
        if target_size >= 12 and positions_needed[PlayerPosition.GOALIE] < 2:
            _donor = max(_skaters, key=lambda p: positions_needed[p])
            positions_needed[_donor] -= 1
            positions_needed[PlayerPosition.GOALIE] += 1

        for position, count in positions_needed.items():
            for _ in range(count):
                age = self._roll_bucket_age(profile)

                player = self._create_enhanced_player(age, position, quality_modifier)
                # Generational rarity gate (Oct 2026): 95+ (Generational) is
                # extremely rare -- only 2% of rolls stay generational, the
                # rest scale down to 94 (Superstar). Mirrors the cap-targeted
                # path's gate so fantasy draft mode doesn't bypass it.
                # Young players (22 and under) are exempt -- they can be
                # high-potential prospects. Final normalization caps the
                # league at the top 8.
                # R3 (2026-10-13): FAIL LOUD (was try/except: pass) -- a
                # silent skip poisons the pool headless with no trace.
                try:
                    if age > 22 and player.overall_rating() >= 95:
                        if random.random() >= 0.02:
                            self._scale_player_to_overall(player, 94)
                except Exception as _e:
                    print("!" * 78)
                    print("!!! R3 generational gate FAILED for a player -- "
                          "95+ may leak through !!!")
                    print(f"!!! Cause: {type(_e).__name__}: {_e}")
                    print("!" * 78)
                    if getattr(self, '_headless_sim', False):
                        raise
                players.append(player)

        return players

    def _generate_free_agents(self, count: int) -> List[Player]:
        """Generate free agent players"""
        free_agents = []
        
        for _ in range(count):
            # Free agents: prime-age fringe plus a veteran tail, not
            # a uniform 22-40 draw (median was 31, 30% were 35+).
            age = random.choices(
                range(21, 40),
                weights=[3, 6, 9, 12, 14, 15, 15, 14, 13, 11, 9, 7,
                         5, 4, 3, 2, 1, 1, 1])[0]
            position = self._get_weighted_position(goalie_share=0.10)
            quality_modifier = random.uniform(0.72, 1.02)  # lower quality; +0.12 offsets the 2026-12-24 dial cut so the FA pool does not sink further
            
            player = self._create_enhanced_player(age, position, quality_modifier)
            free_agents.append(player)
        
        return free_agents
    
    def _generate_prospects_pool(self, count: int) -> List[Player]:
        """Generate prospects for future drafts.

        Hub-footage lane C: this pool is the day-one draft board the
        user actually reads, but it was dealt by _create_enhanced_player
        with a quality dial and a potential grade rolled independently
        -- A+ potential on a 28-32 OVR kid, and no elite current
        prospect in the pool. It now uses the draft generator itself
        (create_prospect: grade-coherent current ability, elite
        prospects exist), so the future classes on the board match the
        classes generate_draft_class deals in later years."""
        from draft_generator import create_prospect
        prospects = []

        for _ in range(count):
            # Draft-pool prospects: mostly 17-19 (future classes),
            # goalies at draft share (~6%, was 15%).
            age = random.choices([16, 17, 18, 19, 20],
                                 weights=[1, 6, 10, 7, 3])[0]
            position = self._get_weighted_position(goalie_share=0.06)
            # Lane E v102 anchor fix: create_prospect's draft_year is
            # the year the player is `age` on Sept 15 (birthdate
            # anchor), NOT his first eligible draft. Passing the
            # eligibility year dealt 16-year-olds born three years
            # late (13 on day one, ineligible until 2031). Anchor at
            # day one (fall 2026), then stamp the eligibility year.
            player = create_prospect(age=age, position=position,
                                     draft_year=2026)
            player.draft_year = 2027 + max(0, 18 - age)
            if age >= 18:
                player.contract = self._generate_contract(player, age)
            prospects.append(player)

        return prospects
    
    def _create_enhanced_player(self, age: int, position: PlayerPosition, quality_modifier: float = 1.0) -> Player:
        """Create a player with enhanced attributes based on database configuration"""
        
        # Select nationality with international factor
        nationality = self._get_weighted_nationality()
        
        # Get appropriate names. Re-roll full-name duplicates within
        # this database (beta11 lane C: org pools were only ~88%
        # unique, max duplicate x4) -- bounded, always terminates.
        _first_pool = EXTENDED_FIRST_NAMES.get(nationality)
        _last_pool = EXTENDED_LAST_NAMES.get(nationality)
        if not _first_pool or not _last_pool:
            try:
                from draft_generator import FIRST_NAMES as _FN, LAST_NAMES as _LN
                _first_pool = _FN.get(nationality, EXTENDED_FIRST_NAMES["Other"])
                _last_pool = _LN.get(nationality, EXTENDED_LAST_NAMES["Other"])
            except Exception:
                _first_pool = EXTENDED_FIRST_NAMES["Other"]
                _last_pool = EXTENDED_LAST_NAMES["Other"]
        try:
            import name_safety as _ns
            _pick_last = lambda: _ns.pick_surname(_last_pool)
        except Exception:
            _pick_last = lambda: random.choice(_last_pool)
        first_name = random.choice(_first_pool)
        last_name = _pick_last()
        _used = getattr(self, "_used_names", None)
        if _used is not None:
            for _ in range(10):
                if f"{first_name} {last_name}".lower() not in _used:
                    break
                first_name = random.choice(_first_pool)
                last_name = _pick_last()
            _used.add(f"{first_name} {last_name}".lower())
        _bp = EXTENDED_BIRTHPLACES.get(nationality)
        if not _bp:
            try:
                from draft_generator import BIRTHPLACES as _BPS
                _bp = _BPS.get(nationality, EXTENDED_BIRTHPLACES["Other"])
            except Exception:
                _bp = EXTENDED_BIRTHPLACES["Other"]
        birthplace = random.choice(_bp)
        
        # Create base player
        player = Player(
            first_name=first_name,
            last_name=last_name,
            age=age,
            primary_position=position
        )
        
        # Set enhanced personal information
        player.birthplace = birthplace
        player.nationality = nationality
        
        # Generate realistic physical attributes
        if position == PlayerPosition.GOALIE:
            # Goalies are typically taller
            feet = random.choices([5, 6], weights=[20, 80])[0]
            inches = random.randint(8, 11) if feet == 5 else random.randint(0, 5)
            player.height = f"{feet}'{inches}\""
            player.weight = random.randint(180, 220)
        elif position in [PlayerPosition.DEFENSE, PlayerPosition.LEFT_DEFENSE, PlayerPosition.RIGHT_DEFENSE]:
            # Defensemen are typically bigger
            feet = random.choices([5, 6], weights=[30, 70])[0]
            inches = random.randint(10, 11) if feet == 5 else random.randint(0, 4)
            player.height = f"{feet}'{inches}\""
            player.weight = random.randint(180, 230)
        else:
            # Forwards have more variation
            feet = random.choices([5, 6], weights=[40, 60])[0]
            inches = random.randint(8, 11) if feet == 5 else random.randint(0, 3)
            player.height = f"{feet}'{inches}\""
            player.weight = random.randint(160, 210)
        
        # Shooting/catching hand: NHL-shaped by position (beta11
        # lane C -- the old North-American roll was 30% left, so
        # fresh leagues were ~63% right-shot, inverted vs real NHL).
        try:
            from draft_generator import roll_handedness as _rh
            player.handedness = _rh(position, nationality)
        except Exception:
            player.handedness = "Left" if random.random() < 0.6 else "Right"

        # Secondary position versatility (mirrors player_generator;
        # NHL rosters used to be 0% versatile, so one injury left a
        # line slot with no natural cover).
        _roll = random.random()
        if position == PlayerPosition.LEFT_WING and _roll < 0.35:
            player.secondary_positions = [PlayerPosition.RIGHT_WING]
        elif position == PlayerPosition.RIGHT_WING and _roll < 0.35:
            player.secondary_positions = [PlayerPosition.LEFT_WING]
        elif position == PlayerPosition.CENTER and _roll < 0.25:
            player.secondary_positions = [random.choice(
                [PlayerPosition.LEFT_WING, PlayerPosition.RIGHT_WING])]
        elif position == PlayerPosition.LEFT_DEFENSE and _roll < 0.30:
            player.secondary_positions = [PlayerPosition.RIGHT_DEFENSE]
        elif position == PlayerPosition.RIGHT_DEFENSE and _roll < 0.30:
            player.secondary_positions = [PlayerPosition.LEFT_DEFENSE]
        
        # Birth date and draft information
        birth_year = 2026 - age  # day one is fall 2026 (2026-27)
        player.birth_date = f"{birth_year}-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
        
        if age >= 19:  # Eligible for draft
            draft_age = random.randint(18, 20)
            player.draft_year = birth_year + draft_age
            if age <= 25:  # Recent draft picks
                player.draft_position = f"Round {random.randint(1, 7)}, Pick {random.randint(1, 31)}"
            else:  # Older players might be undrafted or late picks
                if random.random() < 0.3:
                    player.draft_position = "Undrafted"
                else:
                    player.draft_position = f"Round {random.randint(3, 7)}, Pick {random.randint(1, 31)}"
        else:
            player.draft_year = birth_year + 18
            player.draft_position = "Not yet eligible"
        
        # Career information
        if age >= 20:
            player.pro_debut = f"{random.randint(birth_year + 18, birth_year + 22)}-10-{random.randint(1, 31):02d}"
            player.teams_count = min(random.randint(1, max(1, age - 17)), 6)
            
            tenure_options = ["This season", "2 years", "3 years", "4+ years"]
            weights = [40, 30, 20, 10] if age < 30 else [20, 25, 25, 30]
            player.team_tenure = random.choices(tenure_options, weights=weights)[0]
        else:
            player.pro_debut = "N/A"
            player.teams_count = 1
            player.team_tenure = "This season"
        
        # Potential/peak are set after attributes (below) from the
        # player's actual overall -- the old independent dice dealt
        # potential up to 103 and 30-potential NHL regulars.

        # Health and injury information
        player.is_injured = random.random() < 0.05  # 5% chance of current injury
        player.days_missed = random.randint(0, 15) if not player.is_injured else 0
        player.career_games_missed = random.randint(0, min(50, age * 3))
        
        injury_types = ["None", "Upper body", "Lower body", "Concussion", "Broken bone", "Muscle strain"]
        weights = [70, 10, 10, 3, 4, 3]
        player.last_injury = random.choices(injury_types, weights=weights)[0]
        if player.is_injured:
            # BUG-026: a seeded injury needs a real countdown + type --
            # is_injured=True with games_remaining_injured=0 used to strand
            # the player sidelined forever (recovery only healed positive
            # counters). _process_injury_recovery now also heals zero
            # counters, so old saves recover too.
            player.games_remaining_injured = random.randint(2, 18)
            _t = random.choices(injury_types[1:], weights=weights[1:])[0]
            player.injury_type = _t
            player.last_injury = _t
        
        # Performance statistics based on position and age
        if age >= 18:
            # Season stats should start at 0 for new season
            player.games_played = 0
            
            if position == PlayerPosition.GOALIE:
                player.wins = 0
                player.losses = 0
                player.save_percentage = 0.000
                player.goals_against_avg = 0.00
                player.shutouts = 0
            else:
                # Season stats should start at 0 for new season
                player.goals = 0
                player.assists = 0
                player.points = 0
                player.plus_minus = 0
                player.avg_toi = "0:00"
        
        # Generate enhanced attributes based on age and quality
        self._set_enhanced_attributes(player, age, quality_modifier)

        # PD-08 diversity: intended archetype shape + personality blend
        # + ambition (was: iid attributes, controversy 0, ambition empty
        # for the whole database -- 100% Model professional).
        try:
            from generation_diversity import deal_generation_identity
            deal_generation_identity(player)
        except Exception:
            pass

        # Archetype shaping above moves attributes (and overall)
        # after _set_enhanced_attributes dealt the veteran ceiling
        # band, stranding off-band grades (82 OVR veterans carrying
        # A). Re-deal the band at the final overall.
        if age >= 27:
            try:
                from scouting_profiles import veteran_ceiling_grade
                _grade = veteran_ceiling_grade(
                    age, int(player.overall_rating()),
                    goalie=(position == PlayerPosition.GOALIE))
                player.potential_grade = _grade
                player.true_potential_grade = _grade
                import potential_bands as _pb_final
                _pb_final.seed_band(player, force=True)
            except Exception:
                pass

        # Numeric potential/peak anchored to actual overall + age
        # headroom, clamped to the 1-100 scale.
        _ovr = int(player.overall_rating())
        if age <= 20:
            _head = random.randint(4, 18)
        elif age <= 23:
            _head = random.randint(2, 12)
        elif age <= 26:
            _head = random.randint(0, 6)
        elif age <= 29:
            _head = random.randint(0, 3)
        else:
            _head = 0
        player.potential = max(30, min(97, _ovr + _head))
        player.peak_rating = (player.potential if age <= 29
                              else min(97, _ovr + random.randint(0, 8)))

        # Generate contract information for professional players
        if age >= 18:
            player.contract = self._generate_contract(player, age)

        # Career NHL games: age-plausible service time, not a dice roll.
        # Young players start near zero and accrue real games from here
        # (see _credit_nhl_games_played); veterans arrive with a believable
        # history behind them. Drives waiver exemption.
        try:
            if age <= 20:
                player.nhl_games_played = 0
            elif age <= 22:
                player.nhl_games_played = random.randint(
                    0, (age - 20) * 60)
            else:
                _seasons = age - 21
                _per = random.randint(40, 78)
                if random.random() < 0.25:
                    # Fringe / late-bloomer: less NHL time.
                    _per = random.randint(5, 30)
                player.nhl_games_played = min(1400, _seasons * _per)
        except Exception:
            pass

        return player
    
    def _set_enhanced_attributes(self, player: Player, age: int, quality_modifier: float):
        """Set realistic attributes based on age, position, and quality.

        Uses the native 100-point attribute scale (same as player_generator
        and the sim engine). GEN-INFLATION TUNE (2026-12-24): base range
        56-88 -> 50-82 (mean attr 72 -> 66); with the -5 salary-gate shift
        the cap-targeted NHL curve lands ~5 overall lower (fresh median
        was 78, 85+ = 216-228; target median ~72-73, 85+ ~30-60).

        R3 (2026-10-13): EVERY attribute feeding overall_rating() scales
        with quality_modifier (see _R3_QUALITY_ATTRS). Previously ~45% of
        the overall weight (shooting_power, passing_accuracy/creativity,
        stickhandling, hockey_iq, composure, endurance, off_the_puck,
        one_timer, loose_puck, ...) kept the fixed 50-90 constructor
        defaults, so even max-quality rolls topped out ~87 and the
        generational rarity gates had nothing to gate.
        """

        # Base attribute ranges adjusted by quality (100-point scale)
        # Beta11 lane C: 50-82 -> 48-80 at ordinary quality to offset
        # the smooth age curve (which raised 21-24 and 30+ factors
        # vs the old cliffs) -- without this, 80+ inflated
        # 214-227 -> 263. Elite quality (>1.3) keeps the old range
        # so max-quality rolls still reach 90+ organically (R3 gate).
        _elite = max(0.0, min(1.0, (quality_modifier - 1.0) / 0.7))
        base_min = max(10, int((48 + 2 * _elite) * quality_modifier))
        base_max = min(100, int((80 + 2 * _elite) * quality_modifier))

        # Age-based adjustments: a smooth curve, not cliffs
        # (beta11 lane C -- 20yo and 24yo used to rate identically,
        # and every 30+ player took the same flat 10% haircut, so
        # there was no room for a still-good 34yo regular).
        _AGE_FACTOR = {18: 0.66, 19: 0.72, 20: 0.78, 21: 0.84,
                       22: 0.89, 23: 0.93, 24: 0.96, 30: 0.97,
                       31: 0.96, 32: 0.94, 33: 0.92, 34: 0.90,
                       35: 0.88, 36: 0.86, 37: 0.84}
        if 25 <= age <= 29:
            current_factor = 1.0
        elif age < 18:
            current_factor = 0.62
        elif age > 37:
            current_factor = 0.84
        else:
            current_factor = _AGE_FACTOR[age]

        def _roll(lo: int, hi: int) -> int:
            # Lane C 2026-12-29: gaussian centred on the range (sd
            # ~5) + soft cap, replacing uniform(lo,hi). Uniform to a
            # quality-scaled ceiling of 100 dealt an 89-OVR LW
            # Passing/Strength/Teamwork 100 + Faceoffs 99 (footage):
            # ~42 attrs each with a fat uniform tail. Same centre,
            # so OVR distribution holds; 95+ becomes a signature
            # trait, 97 the generation hard cap.
            from player_generator import compress_attribute as _comp
            mu = (lo + hi) / 2.0
            # Offset soft-cap drag at elite centres so max-quality
            # rolls still reach 90+ overall (R3 dial acceptance);
            # negligible below mu 88 (ordinary starters/stars).
            _sd = 5.0 - min(1.8, max(0.0, mu - 88.0) * 0.35)
            mu += max(0.0, mu - 88.0) * 0.40
            return _comp(random.gauss(mu, _sd) * current_factor)

        is_goalie = player.primary_position == PlayerPosition.GOALIE
        _group = "goalie" if is_goalie else "skater"
        # Deduplicated, order-preserving: every overall input for the
        # position group plus the (non-overall) flavor attrs.
        _seen = set()
        quality_attrs = []
        for _a in _R3_QUALITY_ATTRS[_group] + _R3_QUALITY_ATTRS_FLAVOR:
            if _a not in _seen:
                _seen.add(_a)
                quality_attrs.append(_a)

        _pos = player.primary_position
        _is_d = _pos in (PlayerPosition.DEFENSE,
                         PlayerPosition.LEFT_DEFENSE,
                         PlayerPosition.RIGHT_DEFENSE)
        for attr in quality_attrs:
            if attr in ('faceoffs', 'faceoff_wins') and not is_goalie:
                # Faceoffs are a centre skill: wings take the odd
                # draw, defencemen essentially never (footage: LW 99).
                _mu = (base_min + base_max) / 2.0
                if _pos == PlayerPosition.CENTER:
                    setattr(player, attr, _roll(base_min, base_max))
                elif _is_d:
                    setattr(player, attr, min(70, _roll(
                        int(_mu - 34), int(_mu - 18))))
                else:
                    setattr(player, attr, min(80, _roll(
                        int(_mu - 28), int(_mu - 12))))
                continue
            if _is_d and attr in ('deking', 'one_timer', 'backhand',
                                  'screen_shots'):
                setattr(player, attr, _roll(base_min - 12, base_max - 12))
                continue
            if (not _is_d and not is_goalie and attr in
                    ('shot_blocking', 'bodycheck', 'pokecheck')):
                setattr(player, attr, _roll(base_min - 9, base_max - 9))
                continue
            if is_goalie and attr in _R3_QUALITY_ATTRS["goalie"]:
                # Goalies roll crease attributes higher (their overall
                # weights sum to 1.0, skaters' to 1.10-1.20). PD-08
                # residual: +9/+14 overcorrected -- at AHL quality
                # goalies averaged 73.1 vs skaters 62.0, so the AHL
                # top-8 and 10-12 of the U23 top-20 were all goalies
                # on $850k. +1/+4 aligns the means (elite slots
                # re-roll/steer quality, so starters still reach 85+).
                lo, hi = min(100, base_min + 1), min(100, base_max + 4)
            else:
                lo, hi = base_min, base_max
            setattr(player, attr, _roll(lo, hi))

        # Off-position families: constructor defaults (50-90 uniform)
        # used to leave skaters with 70-median goaltending and goalies
        # with 67-median shooting / 72-median faceoffs.
        from player_generator import compress_attribute as _comp2
        if is_goalie:
            for _a in ('shooting', 'shooting_accuracy', 'shooting_power',
                       'wristshot', 'slapshot', 'one_timer', 'backhand',
                       'checking', 'bodycheck', 'deking', 'faceoffs',
                       'faceoff_wins', 'deflections', 'screen_shots',
                       'offensive_awareness'):
                setattr(player, _a, _comp2(random.gauss(36, 6)))
            for _a in ('skating', 'agility', 'balance', 'stamina',
                       'anticipation', 'vision'):
                setattr(player, _a, _roll(base_min - 6, base_max - 6))
        else:
            for _a in ('goaltending', 'reflexes', 'rebound_control',
                       'glove_hand', 'stick_side', 'breakaway_skill'):
                setattr(player, _a, _comp2(random.gauss(34, 6)))

        # injury_proneness: lower is better (1-100 scale) -- not quality-scaled.
        player.injury_proneness = random.randint(5, 50)

        # Set playing tendencies
        player.shooting_tendency = random.randint(20, 80)
        player.hitting_tendency = random.randint(20, 80)

        # Positioning split (2026-09-28, per Muck): every skater gets
        # offensive_positioning (getting open, net-front spot wins, shot
        # quality) and defensive_positioning (gap control, box-outs, blocks,
        # takeaways) on the native 100-point scale, tilted by position --
        # forwards lean offensive, defensemen lean defensive. Goalies keep
        # the single `positioning` (crease). ~1.5% unicorns come out elite
        # at both ends (the Bergeron/Coffey mold).
        if player.primary_position != PlayerPosition.GOALIE:
            _is_dman = player.primary_position in (
                PlayerPosition.DEFENSE, PlayerPosition.LEFT_DEFENSE,
                PlayerPosition.RIGHT_DEFENSE)
            if _is_dman:
                _off_range = (max(1, base_min - 12), max(1, base_max - 4))
                _def_range = (base_min + 2, min(100, base_max + 8))
            else:
                _off_range = (base_min + 2, min(100, base_max + 8))
                _def_range = (max(1, base_min - 12), max(1, base_max - 4))
            _off, _dfn = mesh_system.roll_positioning_split(
                _off_range[0], _off_range[1], _def_range[0], _def_range[1])
            from player_generator import compress_attribute as _comp3
            player.offensive_positioning = _comp3(_off * current_factor)
            player.defensive_positioning = _comp3(_dfn * current_factor)
        
        # Set potential grade. Veterans (27+): remaining ceiling is
        # ~the player he already is, declining with age -- assign the
        # shared age-aware band grade exactly (scouting_profiles.
        # veteran_ceiling_grade, the same table perceived display
        # caps with), no dice and no truthful-bump. The old path
        # rolled B-/C then bumped to cover overall, and rarity
        # normalization later scaled 90+ stars to 84-89 keeping A+,
        # so most top-of-board veterans read A+ in the fantasy pool.
        if age >= 27:
            try:
                if int(player.overall_rating()) > 94:
                    self._scale_player_to_overall(player, 94)
                from scouting_profiles import veteran_ceiling_grade
                _grade = veteran_ceiling_grade(
                    age, int(player.overall_rating()),
                    goalie=is_goalie)
                player.potential_grade = _grade
                player.true_potential_grade = _grade
            except Exception:
                pass  # grade stays as dealt; never break generation
            try:
                import potential_bands as _pb_vet
                _pb_vet.seed_band(player, force=True)
            except Exception:
                pass
            return
        if age < 23:
            potential_grades = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D", "F"]
            # 2026-12-24: was [0.5,2,5,8,12,15,20,20,12,4,1.5] -- cap-80+
            # grades (A+..B) on 27.5% of every young player in the DB.
            # Now 10%, in line with the deflated draft table; the
            # truthful-grade bump below still covers current stars.
            weights = [0.2, 0.8, 2, 2, 5, 9, 18, 27, 20, 11, 5]
        else:
            # Older players have lower potential for growth
            potential_grades = ["B-", "C+", "C", "C-", "D", "F"]
            weights = [5, 15, 25, 30, 20, 5]

        player.potential_grade = random.choices(potential_grades, weights=weights)[0]

        # Coherent grades (hub-footage lane C): the grade dice were
        # independent of the quality dial, so a bottom-of-pool kid
        # could draw A+ (cap 90) at 30 OVR while a 62-OVR prospect
        # drew C. Cap the dealt grade at what his current ability
        # projects to: prime-projected overall (current / age factor
        # for the young, current for veterans) plus an age headroom.
        # Only ever downgrades the dice; the truthful bump below still
        # raises grades that sit under the player he already is.
        try:
            import potential_bands as _pb_cap
            _ovr_now = int(player.overall_rating())
            _proj = (_ovr_now / current_factor if age <= 29
                     else float(_ovr_now))
            _headroom = (16.0 if age <= 20 else 13.0 if age <= 23
                         else 9.0 if age <= 26 else 6.0 if age <= 29
                         else 2.0)
            _max_cap = _proj + _headroom
            if _pb_cap.grade_cap(player.potential_grade) > _max_cap:
                _by_cap = sorted(
                    (( _pb_cap.grade_cap(g), i, g) for i, g in enumerate(
                        ["F", "D", "D+", "C-", "C", "C+", "B-", "B",
                         "A-", "B+", "A", "A+"])))
                _legal = [g for cap, _i, g in _by_cap if cap <= _max_cap]
                _floor = [g for cap, _i, g in _by_cap
                          if cap >= _ovr_now - 2]
                player.potential_grade = (
                    _legal[-1] if _legal and
                    _pb_cap.grade_cap(_legal[-1]) >= _ovr_now - 2
                    else (_floor[0] if _floor else player.potential_grade))
        except Exception:
            pass  # grade stays as rolled; never break generation on this

        # R3 (2026-10-13): truthful grades. A generated player's grade cap
        # must cover his actual overall -- otherwise the monthly
        # development engine treats him as over-potential and grinds him
        # down toward the cap (a 96 OVR with a "C" grade melts). Prospects
        # keep their rolled ceiling: grades only ever move UP here, never
        # down, so an 18-year-old's A+ still means "can reach 90"
        # (2026-12-24: A+ cap 99 -> 90, aligned with potential_bands).
        try:
            _ovr = int(player.overall_rating())
            if _ovr > 94:
                # Direct generation cap (beta11 lane C): a 95+ roll's
                # potential band clamps at 94, so his cap reads 90 and
                # development melts him. League rarity normalization
                # already scales excess 95+ to 94; do it here too so
                # every generation path is truthful.
                self._scale_player_to_overall(player, 94)
                _ovr = int(player.overall_rating())
            # 2026-12-24: bump only to within 2 of overall -- the band
            # seeded below centres on the actual overall, so a coarse
            # grade cap 1-2 under him no longer melts him, and bumping
            # every 83-84 veteran to B+ (cap 85) was itself inflation.
            if int(player._potential_cap()) < _ovr - 2:
                _ladder = list(Player.POTENTIAL_LADDER)
                try:
                    _idx = _ladder.index(
                        (player.potential_grade or "C").strip().upper())
                except ValueError:
                    _idx = _ladder.index("C")
                while (_idx < len(_ladder) - 1
                       and int(player._potential_cap()) < _ovr - 2):
                    _idx += 1
                    player.potential_grade = _ladder[_idx]
                # The displayed ceiling is the truth for generated players;
                # the hidden-gem machinery assigns divergent true grades
                # later (draft/scouting), never at generation.
                player.true_potential_grade = player.potential_grade
        except Exception:
            pass  # grade stays as rolled; never break generation on this
        # GEN-INFLATION TUNE (2026-12-24): seed the potential band now,
        # centred on max(grade cap, current overall). Grade caps are
        # coarse (B 82 -> B+ 85 -> A- 84 -> A 87 -> A+ 90), so the
        # truthful bump alone dealt cap-85+ to every 83-84 veteran
        # (118-143 on fresh NHL rosters) and cap-90+ to every 88+.
        # With the band seeded at generation the effective ceiling is
        # the player's own overall for established players, and only
        # genuine young high-grade players carry a ceiling above it.
        try:
            import potential_bands as _pb
            _pb.seed_band(player, force=True)
        except Exception:
            pass
    
    def _generate_contract(self, player: Player, age: int) -> Contract:
        """Generate a realistic contract for a player.

        Lane-C second pass: priced from perceived/public inputs only
        (salary_cap_system._gen_contract_terms -- market belief,
        age/status prior, pedigree, position, seeded agent noise).
        The old path gated on sealed overall and stamped clauses
        from the truth-reading clause_demand_score. The end-of-
        generation pass reprices NHL/FA/org/draft pools once club
        identity is known; this stamp keeps every candidate and
        non-NHL deal perceived-priced in the meantime."""
        from salary_cap_system import (
            _assign_gen_contract, _gen_contract_terms)
        contract = Contract()
        player.contract = contract
        terms = _gen_contract_terms(player)
        _assign_gen_contract(player, terms, terms[1], with_clause=True)
        return contract

    def _get_weighted_nationality(self) -> str:
        """Get nationality with international factor applied"""
        
        # Adjust distribution based on international factor
        # NHL-shaped nationality mix (beta11 lane C: Canada was
        # 45-48%, USA 23-25%, and 7-10% carried the visible label
        # "Other" -- now split into real hockey nations).
        base_dist = {
            "Canada": 0.425,
            "USA": 0.285,
            "Sweden": 0.09,
            "Finland": 0.05,
            "Russia": 0.04,
            "Czech": 0.035,
            "Slovakia": 0.025,
            "Switzerland": 0.02,
            "Germany": 0.015,
            "Latvia": 0.01,
            "Denmark": 0.005,
            # Real NHL tail (~2% combined): hockey nations beyond the
            # big eleven, dealt from draft_generator name pools.
            "Norway": 0.003, "Austria": 0.003, "France": 0.002,
            "Slovenia": 0.002, "Belarus": 0.003, "Ukraine": 0.002,
            "Kazakhstan": 0.002, "Italy": 0.001, "Great Britain": 0.001,
            "Japan": 0.001,
        }
        
        # Increase international representation
        if self.config.international_factor > 1.0:
            # Reduce North American representation
            reduction = (self.config.international_factor - 1.0) * 0.5
            base_dist["Canada"] -= reduction * 0.6
            base_dist["USA"] -= reduction * 0.4
            
            # Increase international representation
            international_keys = ["Sweden", "Finland", "Russia", "Czech",
                                  "Slovakia", "Switzerland", "Germany",
                                  "Latvia", "Denmark"]
            boost_per_country = reduction / len(international_keys)
            
            for key in international_keys:
                base_dist[key] += boost_per_country
        
        # Ensure values are positive and sum to 1
        total = sum(base_dist.values())
        base_dist = {k: max(0.0005, v/total) for k, v in base_dist.items()}  # 1% floor dealt every tail nation ~1% (PD-08)
        
        countries = list(base_dist.keys())
        weights = list(base_dist.values())
        
        return random.choices(countries, weights=weights)[0]
    
    def _get_weighted_position(self, goalie_share: float = 0.08) -> PlayerPosition:
        """Get position with realistic distribution (goalies were 15%)."""
        _skater = 1.0 - goalie_share
        distribution = {
            PlayerPosition.CENTER: 0.235 * _skater,
            PlayerPosition.LEFT_WING: 0.205 * _skater,
            PlayerPosition.RIGHT_WING: 0.205 * _skater,
            PlayerPosition.LEFT_DEFENSE: 0.178 * _skater,
            PlayerPosition.RIGHT_DEFENSE: 0.177 * _skater,
            PlayerPosition.GOALIE: goalie_share
        }
        
        positions = list(distribution.keys())
        weights = list(distribution.values())
        
        return random.choices(positions, weights=weights)[0]

def get_database_options() -> Dict[str, DatabaseConfig]:
    """Return available database configuration options"""
    return DATABASE_CONFIGURATIONS


def backfill_team_staff(league):
    """Additive old-save backfill for the R5 staff redesign.

    Saves generated before the full 24-role TEAM_STAFF_TEMPLATE get every
    club topped up to the template counts and the free-agent staff pool
    topped up to the per-role minimums. Existing staff are never removed
    or duplicated; unique roles (GM, head coach) are never doubled.
    One normalization does modify a role: hub-footage lane C -- a club
    has exactly one HEAD_COACH, so surplus head coaches in old saves
    (the AHL bench boss was generated as a second HEAD_COACH) are
    demoted to ASSOCIATE_COACH, keeping their assignment. Hub cycle 1
    applies the same rule to the front office: exactly one
    GENERAL_MANAGER per club, surplus GMs (the farm GM) demoted to
    ASSISTANT_GENERAL_MANAGER, keeping their assignment. Never
    raises -- a failed backfill just leaves the save as it was.
    """
    try:
        from game_classes import Staff, StaffRole, default_staff_budget
    except Exception:
        return
    try:
        teams = list(getattr(league, "teams", None) or [])
        if not teams:
            return
        first_names = ["Adam", "Alex", "Andrew", "Brian", "Chris", "Dan",
                       "Dave", "Eric", "Frank", "Jack", "James", "Joe",
                       "John", "Kevin", "Mark", "Mike", "Paul", "Scott",
                       "Steve", "Tim", "Todd", "Tom"]
        last_names = ["Anderson", "Brown", "Clark", "Davis", "Harris",
                      "Johnson", "Jones", "Lewis", "Martin", "Miller",
                      "Moore", "Smith", "Taylor", "Thomas", "Thompson",
                      "White", "Williams", "Wilson", "Young"]

        def _make(role, salary, assignment="nhl"):
            age = random.randint(35, 65)
            member = Staff(
                first_name=random.choice(first_names),
                last_name=random.choice(last_names),
                role=role,
                age=age,
                experience=random.randint(
                    1, min(20, max(1, age - 22))),
                assignment=assignment,
            )
            # Role base x rating factor, same as generation: no
            # noise that lets a weak staffer out-earn a strong one.
            member.salary = staff_salary_for(
                role, member.overall_rating, base=int(salary))
            return member

        unique_roles = {StaffRole.GENERAL_MANAGER, StaffRole.HEAD_COACH}
        # AHL affiliate positions (Muck 2026-10-02): old saves may lack
        # the farm staff entirely; backfill them too.
        ahl_backfill = [
            (StaffRole.ASSOCIATE_COACH, 1, 200_000),
            (StaffRole.ASSISTANT_COACH, 2, 120_000),
            (StaffRole.GOALIE_COACH, 1, 110_000),
            # Farm GM = AGM+ahl, never a second GENERAL_MANAGER.
            (StaffRole.ASSISTANT_GENERAL_MANAGER, 1, 150_000),
        ]
        for team in teams:
            staff = getattr(team, "staff", None)
            if not isinstance(staff, list):
                try:
                    team.staff = staff = []
                except Exception:
                    continue
            if getattr(team, "staff_budget", None) is None:
                try:
                    team.staff_budget = default_staff_budget(
                        getattr(team, "team_name", ""))
                except Exception:
                    pass
            league_name = getattr(team, "league_name", "") or ""
            is_nhl = league_name == "National Hockey League"
            # Exactly one head coach per club (hub-footage lane C):
            # keep the NHL-assignment HC (else the first), demote any
            # surplus -- the old AHL bench boss -- to associate.
            _hcs = [s for s in staff
                    if getattr(s, "role", None) == StaffRole.HEAD_COACH]
            if len(_hcs) > 1:
                _keep = next(
                    (s for s in _hcs
                     if str(getattr(s, "assignment", "") or "").lower()
                     != "ahl"), _hcs[0])
                for s in _hcs:
                    if s is not _keep:
                        s.role = StaffRole.ASSOCIATE_COACH
            # Exactly one general manager per club (hub cycle 1):
            # keep the NHL-assignment GM (else the first), demote any
            # surplus -- the old farm GM -- to assistant GM.
            _gms = [s for s in staff
                    if getattr(s, "role", None)
                    == StaffRole.GENERAL_MANAGER]
            if len(_gms) > 1:
                _keep = next(
                    (s for s in _gms
                     if str(getattr(s, "assignment", "") or "").lower()
                     != "ahl"), _gms[0])
                for s in _gms:
                    if s is not _keep:
                        s.role = StaffRole.ASSISTANT_GENERAL_MANAGER
            have = {}
            have_ahl = {}
            for s in staff:
                r = getattr(s, "role", None)
                have[r] = have.get(r, 0) + 1
                if str(getattr(s, "assignment", "") or "").lower() == "ahl":
                    have_ahl[r] = have_ahl.get(r, 0) + 1
            # NHL template backfill (skip for non-NHL teams; they get
            # their own smaller complement at generation time).
            if is_nhl:
                for role, count, salary in TEAM_STAFF_TEMPLATE:
                    try:
                        missing = int(count) - int(have.get(role, 0))
                    except Exception:
                        missing = 0
                    if missing <= 0:
                        continue
                    if role in unique_roles and have.get(role, 0) >= 1:
                        continue  # never double the GM / head coach
                    for _ in range(missing):
                        try:
                            staff.append(_make(role, salary))
                        except Exception:
                            break
                        have[role] = have.get(role, 0) + 1
                # AHL affiliate staff backfill (assignment="ahl").
                for role, count, salary in ahl_backfill:
                    try:
                        missing = int(count) - int(have_ahl.get(role, 0))
                    except Exception:
                        missing = 0
                    if missing <= 0:
                        continue
                    for _ in range(missing):
                        try:
                            staff.append(_make(role, salary, assignment="ahl"))
                        except Exception:
                            break
                        have_ahl[role] = have_ahl.get(role, 0) + 1
            # Repair existing staff (lane C): restored saves bypass
            # Staff.__post_init__, so re-apply the generation
            # invariants that are facts, not choices -- experience
            # cannot predate age 22, and the GM out-rates his AGM(s).
            # Morale and negotiated salaries are deliberately NOT
            # reset here: morale is a living system that earns its
            # extremes, and a negotiated deal is the user's call.
            for s in staff:
                clamp_staff_experience(s)
            ensure_gm_outrates_agm(staff)

        # Free-agent pool: guarantee the per-role minimums for hireable
        # roles so old saves can hire into any position.
        try:
            pool = getattr(league, "free_agent_staff", None)
            if not isinstance(pool, list):
                pool = []
                league.free_agent_staff = pool
            pool_have = {}
            for s in pool:
                clamp_staff_experience(s)
                r = getattr(s, "role", None)
                pool_have[r] = pool_have.get(r, 0) + 1
            for role in HIREABLE_STAFF_ROLES:
                need = 6 - int(pool_have.get(role, 0))
                for _ in range(max(0, need)):
                    try:
                        age = random.randint(30, 70)
                        pool.append(Staff(
                            first_name=random.choice(first_names),
                            last_name=random.choice(last_names),
                            role=role,
                            age=age,
                            experience=random.randint(
                                5, max(5, min(25, age - 22))),
                        ))
                    except Exception:
                        break
        except Exception:
            pass
    except Exception:
        pass

def generate_database(config_name: str) -> League:
    """Generate a database using the specified configuration"""
    
    if config_name not in DATABASE_CONFIGURATIONS:
        raise ValueError(f"Unknown database configuration: {config_name}")
    
    config = DATABASE_CONFIGURATIONS[config_name]
    generator = DatabaseGenerator(config)
    
    return generator.generate_comprehensive_database()


def verify_all_teams_staffed(league):
    """Verify every NHL team has the full staff complement.

    (Muck 2026-10-02: "every team*" -- ALL 32 clubs must start fully
    staffed, not just the user's team.) Returns a dict mapping team name
    to a list of missing (role, expected, actual) tuples; empty dict
    means every NHL club is fully staffed. Never raises.
    """
    result = {}
    try:
        from game_classes import StaffRole
    except Exception:
        return result
    try:
        teams = list(getattr(league, "teams", None) or [])
    except Exception:
        return result
    # Expected NHL complement: template counts for assignment="nhl"
    # staff plus the AHL affiliate positions for assignment="ahl".
    ahl_expected = {
        StaffRole.ASSOCIATE_COACH: 1,
        StaffRole.ASSISTANT_COACH: 2,
        StaffRole.GOALIE_COACH: 1,
        # Farm GM is AGM+ahl: exactly one GENERAL_MANAGER per club.
        StaffRole.ASSISTANT_GENERAL_MANAGER: 1,
    }
    for team in teams:
        try:
            if (getattr(team, "league_name", "") or "") != "National Hockey League":
                continue
            staff = getattr(team, "staff", None) or []
            have_nhl = {}
            have_ahl = {}
            for s in staff:
                r = getattr(s, "role", None)
                if str(getattr(s, "assignment", "") or "").lower() == "ahl":
                    have_ahl[r] = have_ahl.get(r, 0) + 1
                else:
                    have_nhl[r] = have_nhl.get(r, 0) + 1
            missing = []
            for role, count, _salary in TEAM_STAFF_TEMPLATE:
                actual = have_nhl.get(role, 0)
                if actual < count:
                    missing.append((role.value, count, actual))
            for role, count in ahl_expected.items():
                actual = have_ahl.get(role, 0)
                if actual < count:
                    missing.append((role.value + " (AHL)", count, actual))
            if missing:
                result[getattr(team, "team_name", "?")] = missing
        except Exception:
            continue
    return result


# Example usage and testing
if __name__ == "__main__":
    # Test small database generation
    print("Testing database generation...")
    
    config = DATABASE_CONFIGURATIONS["Small"]
    generator = DatabaseGenerator(config)
    
    # Test individual components
    print("\nTesting player creation...")
    test_player = generator._create_enhanced_player(25, PlayerPosition.CENTER, 1.0)
    print(f"Created: {test_player.full_name} ({test_player.nationality}) - {test_player.overall_rating()}")
    
    print("\nDatabase configurations available:")
    for name, config in DATABASE_CONFIGURATIONS.items():
        print(f"- {name}: {config.description}")
