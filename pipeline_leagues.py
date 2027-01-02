# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Pipeline leagues: real standings for juniors / college / Europe.

``pipeline_live.py`` owns assignments, roles, player stat lines,
injuries, rights clocks and AI farm management. Until now its external
routes (OHL/WHL/QMJHL/USHL, NCAA, SHL/Liiga/KHL/NL/DEL) were
statistical only: a prospect played on random days for no club, in no
table, chasing nothing. This module is the missing league layer:

- clubs: every external league has a fixed set of fictional clubs
  (the game carries no real junior/college/European club data, so
  these are plausible stand-ins; the tracked prospects on them are
  the real pool). Each tracked prospect is assigned to a club in his
  league -- balanced by tracked-prospect load, stable across seasons
  and league changes (``pipeline_state["club_by_league"]``), so a
  loan/promotion/return keeps his club identity where it can.
- schedules: deterministic round-robin fixtures per league/season,
  regenerated from the seed on demand and cached in-process -- never
  persisted, so saves and the MP host snapshot stay small. Matchdays
  spread across each league's real window (NCAA on Fri/Sat).
- results/standings: club strength = seeded base strength around the
  league's par overall + a capped contribution from the NHL-owned
  prospect pool actually assigned to that club (overall vs par,
  role-weighted, goalies weighted up), refreshed on a fixed 7-day
  epoch so catch-up jumps and day-by-day play agree. Game results
  are a pure function of (seed, season, league, game id, strength
  snapshot): replaying a date reproduces the same scores. Points
  systems match the real leagues (3-2-1-0 in SHL/Liiga/NL/DEL,
  2-1-0 in CHL/USHL/NCAA/KHL); tables sort pts, regulation wins,
  goal difference, goals for. Form (last 10), streaks and home/away
  splits ride the table.
- playoffs/champions: top 8, seeded bracket, best-of-7 (CHL/Europe),
  best-of-5 (USHL), single elimination (NCAA, Frozen Four naming),
  plus a Memorial Cup round-robin + final among the three CHL
  champions and a host club. Champions, runners-up and awards
  (MVP, scoring champion, top goalie, top prospect -- from tracked
  production where a tracked player qualifies, otherwise a generated
  club star) are recorded in a capped history, pushed to news, and
  inboxed to human clubs whose prospect won something.
- feeding pipeline_live: a prospect now plays on his club's actual
  game days (regular season and playoffs), his production is nudged
  by club-vs-opponent strength, a goalie's W/L is his club's result,
  and plus/minus leans with the real margin. Club form/strength and
  honours produce a bounded ``context_factor`` (0.92..1.10) on the
  player that pipeline_live's weekly development and
  ``prospect_development.development_environment_factor`` consume;
  winning clubs also drift morale up, losing clubs down (small,
  weekly). Playoff games are counted separately in the live line.
- persistence / MP: all state is plain JSON in
  ``league.revolutionary_state["pipeline_leagues"]`` (standings,
  capped recent results, brackets, strengths, history) plus the
  per-player club/context fields in ``player.pipeline_state`` -- both
  already ride ``save_load_system`` and therefore the MP host
  snapshot. Advancing is host-authority exactly like pipeline_live:
  an MP client app is a no-op and sees tables through STATE_SYNC.
  ``advance_day`` is idempotent per date and processes every missed
  date in order, so a catch-up jump lands on the same tables as
  day-by-day play.

Honest scope: clubs have no rosters beyond tracked prospects (the
rest of each club is its seeded base strength); there are no trades,
drafts or relegation inside these leagues; club assignment balances
tracked load rather than modelling real junior drafts/rights.
"""

from __future__ import annotations

import math
import logging
import random
from datetime import date, timedelta
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from world_leagues import (CLUBS_2026, MORE_LEAGUES, PAR_OFFSET,
                           PLAYOFF_CLUBS, rows as _rows)

__all__ = [
    "LEAGUES", "league_codes", "ensure_state", "ensure_season",
    "assign_clubs", "club_for_player", "advance_day", "advance_to",
    "player_game_context", "standings_table", "recent_results",
    "upcoming_fixtures", "playoff_bracket", "champions_history",
    "tracked_prospects", "league_players", "summary", "tables_data",
]

VERSION = 1
EXTERNAL_ROUTES = ("juniors", "college", "europe", "minor")
_RESULTS_CAP = 140          # recent results kept per league
_HISTORY_CAP = 1500         # champion/award records kept, all leagues
_CATCHUP_CAP_DAYS = 400


def _clubs(*rows: Tuple[str, str, str]) -> List[Dict[str, str]]:
    return [{"id": abbr, "city": city, "name": name,
             "full": f"{city} {name}"} for city, name, abbr in rows]


# window: (start (m,d), end (m,d)) regular season; games = per club.
# points: "3pt" = 3-2-1-0, "2pt" = 2-1-0. series_wins: wins to take
# a playoff series (1 = single elimination). par mirrors
# prospect_development.LEAGUE_ENVIRONMENTS (DEL priced like NL there).
LEAGUES: Dict[str, Dict[str, Any]] = {
    "OHL": dict(route="juniors", name="Ontario Hockey League",
                games=68, window=((9, 25), (3, 25)), points="2pt",
                series_wins=4, par=64, goals=3.45, trophy="J. Ross Robertson Cup",
                clubs=_clubs(
                    ("London", "Royals", "LDN"), ("Windsor", "Bordermen", "WSR"),
                    ("Kitchener", "Rangers", "KIT"), ("Guelph", "Storm", "GUE"),
                    ("Oshawa", "Generals", "OSH"), ("Kingston", "Frontenacs", "KGN"),
                    ("Ottawa", "Capitals", "OTT"), ("Barrie", "Colts", "BAR"),
                    ("Sudbury", "Wolves", "SBY"), ("Sault Ste. Marie", "Voyageurs", "SSM"),
                    ("Flint", "Firebirds", "FLT"), ("Saginaw", "Spirit", "SAG"),
                    ("Erie", "Otters", "ERI"), ("Niagara", "IceDogs", "NIA"),
                    ("Peterborough", "Petes", "PBO"), ("North Bay", "Battalion", "NBY"))),
    "WHL": dict(route="juniors", name="Western Hockey League",
                games=68, window=((9, 25), (3, 25)), points="2pt",
                series_wins=4, par=64, goals=3.35, trophy="Ed Chynoweth Cup",
                clubs=_clubs(
                    ("Kelowna", "Rockets", "KEL"), ("Kamloops", "Blazers", "KAM"),
                    ("Vancouver", "Giants", "VAN"), ("Victoria", "Royals", "VIC"),
                    ("Prince George", "Cougars", "PGC"), ("Edmonton", "Oil Kings", "EDM"),
                    ("Calgary", "Hitmen", "CGY"), ("Red Deer", "Rebels", "RDR"),
                    ("Medicine Hat", "Tigers", "MHT"), ("Lethbridge", "Hurricanes", "LET"),
                    ("Saskatoon", "Blades", "SAS"), ("Regina", "Pats", "REG"),
                    ("Moose Jaw", "Warriors", "MJW"), ("Brandon", "Wheat Kings", "BRN"),
                    ("Winnipeg", "Ice", "WPG"), ("Portland", "Winterhawks", "POR"))),
    "QMJHL": dict(route="juniors", name="Quebec Major Junior Hockey League",
                  games=68, window=((9, 25), (3, 25)), points="2pt",
                  series_wins=4, par=64, goals=3.50, trophy="Gilles-Courteau Trophy",
                  clubs=_clubs(
                      ("Quebec", "Remparts", "QUE"), ("Rimouski", "Oceanic", "RIM"),
                      ("Chicoutimi", "Sagueneens", "CHI"), ("Shawinigan", "Cataractes", "SHA"),
                      ("Drummondville", "Voltigeurs", "DRU"), ("Sherbrooke", "Phoenix", "SHE"),
                      ("Gatineau", "Olympiques", "GAT"), ("Rouyn-Noranda", "Huskies", "ROU"),
                      ("Val-d'Or", "Foreurs", "VDO"), ("Blainville", "Armada", "BLB"),
                      ("Moncton", "Wildcats", "MON"), ("Halifax", "Mooseheads", "HAL"),
                      ("Saint John", "Sea Dogs", "SNB"), ("Charlottetown", "Islanders", "CHA"),
                      ("Cape Breton", "Eagles", "CAP"), ("Acadie-Bathurst", "Titan", "BAT"))),
    "USHL": dict(route="juniors", name="United States Hockey League",
                 games=62, window=((9, 25), (4, 5)), points="2pt",
                 series_wins=3, par=62, goals=3.15, trophy="Clark Cup",
                 clubs=_clubs(
                     ("Chicago", "Steel", "CHI"), ("Muskegon", "Lumberjacks", "MUS"),
                     ("Dubuque", "Fighting Saints", "DUB"), ("Waterloo", "Black Hawks", "WAT"),
                     ("Cedar Rapids", "RoughRiders", "CRR"), ("Green Bay", "Gamblers", "GBG"),
                     ("Madison", "Capitols", "MAD"), ("Youngstown", "Phantoms", "YOU"),
                     ("Fargo", "Force", "FAR"), ("Sioux Falls", "Stampede", "SXF"),
                     ("Sioux City", "Musketeers", "SXC"), ("Omaha", "Lancers", "OMA"),
                     ("Lincoln", "Stars", "LIN"), ("Des Moines", "Buccaneers", "DSM"),
                     ("Tri-City", "Storm", "TRI"), ("NTDP", "U18s", "USA"))),
    "NCAA": dict(route="college", name="NCAA Division I",
                 games=40, window=((10, 10), (3, 15)), points="2pt",
                 series_wins=1, par=66, goals=2.95, trophy="National Championship",
                 clubs=_clubs(
                     ("Northwood State", "Mariners", "NWS"), ("Lakeview", "Lakers", "LKV"),
                     ("Harbor State", "Sailors", "HBS"), ("Capital City", "Senators", "CPC"),
                     ("Northern Plains", "Bison", "NPL"), ("Mile High", "Pioneers", "MHU"),
                     ("Great Lakes", "Voyageurs", "GLU"), ("New England", "Minutemen", "NEU"),
                     ("Empire State", "Knights", "ESU"), ("Keystone", "Mountaineers", "KSU"),
                     ("North Star", "Gophers", "NSU"), ("Badger State", "Badgers", "BGS"),
                     ("Buckeye State", "Buckeyes", "BOS"), ("Wolverine State", "Wolverines", "WVS"),
                     ("Prairie State", "Cyclones", "PSU"), ("Cascade", "Mountaineers", "CSC"))),
    "SHL": dict(route="europe", name="Swedish Hockey League",
                games=52, window=((9, 15), (3, 15)), points="3pt",
                series_wins=4, par=70, goals=2.75, trophy="Le Mat Trophy",
                clubs=_clubs(
                    ("Stockholm", "Royals", "STO"), ("Gothenburg", "Sailors", "GOT"),
                    ("Malmo", "Redhawks", "MAL"), ("Linkoping", "Lions", "LIN"),
                    ("Jonkoping", "Kings", "JON"), ("Karlstad", "Wolves", "KAR"),
                    ("Orebro", "Eagles", "ORE"), ("Lulea", "Bears", "LUL"),
                    ("Skelleftea", "Miners", "SKE"), ("Vaxjo", "Lakers", "VAX"),
                    ("Rogle", "Bandits", "ROG"), ("Farjestad", "Stars", "FAR"),
                    ("Brynäs", "Tigers", "BRY"), ("Timra", "Red Eagles", "TIM"))),
    "Liiga": dict(route="europe", name="Liiga (Finland)",
                  games=60, window=((9, 10), (3, 15)), points="3pt",
                  series_wins=4, par=69, goals=2.85, trophy="Kanada-malja",
                  clubs=_clubs(
                      ("Helsinki", "Jokers", "HEL"), ("Tampere", "Lynxes", "TAM"),
                      ("Turku", "Swans", "TUR"), ("Oulu", "Stoats", "OUL"),
                      ("Jyvaskyla", "Hurricanes", "JYV"), ("Kuopio", "KalPa", "KUO"),
                      ("Lahti", "Pelicans", "LAH"), ("Rauma", "Lukko", "RAU"),
                      ("Pori", "Aces", "POR"), ("Vaasa", "Sport", "VAA"),
                      ("Lappeenranta", "SaiPa", "LAP"), ("Hameenlinna", "Knights", "HAM"),
                      ("Espoo", "Blues", "ESP"), ("Mikkeli", "Jukurit", "MIK"),
                      ("Kouvola", "KooKoo", "KOU"), ("Joensuu", "Wolves", "JOE"))),
    "KHL": dict(route="europe", name="Kontinental Hockey League",
                games=68, window=((9, 1), (3, 20)), points="2pt",
                series_wins=4, par=74, goals=2.80, trophy="Gagarin Cup",
                clubs=_clubs(
                    ("Moscow", "Army", "MOS"), ("St. Petersburg", "Sailors", "SPB"),
                    ("Kazan", "Leopards", "KAZ"), ("Ufa", "Salavat", "UFA"),
                    ("Magnitogorsk", "Steelers", "MAG"), ("Omsk", "Hawks", "OMS"),
                    ("Novosibirsk", "Snowmen", "NOV"), ("Yaroslavl", "Locomotive", "YAR"),
                    ("Chelyabinsk", "Tractors", "CHE"), ("Yekaterinburg", "Motorists", "YEK"),
                    ("Nizhny Novgorod", "Deer", "NNV"), ("Minsk", "Bison", "MIN"),
                    ("Astana", "Snow Leopards", "AST"), ("Khabarovsk", "Tigers", "KHA"),
                    ("Vladivostok", "Admirals", "VLA"), ("Sochi", "Leopards", "SOC"))),
    "NL": dict(route="europe", name="National League (Switzerland)",
               games=52, window=((9, 15), (3, 5)), points="3pt",
               series_wins=4, par=70, goals=2.95, trophy="Swiss Championship",
               clubs=_clubs(
                   ("Zurich", "Lions", "ZUR"), ("Bern", "Bears", "BER"),
                   ("Davos", "Ibex", "DAV"), ("Lugano", "Foxes", "LUG"),
                   ("Geneva", "Eagles", "GEN"), ("Lausanne", "Lions", "LAU"),
                   ("Fribourg", "Dragons", "FRI"), ("Zug", "Bulls", "ZUG"),
                   ("Biel", "Seelanders", "BIE"), ("Ambri", "Leventina", "AMB"),
                   ("Langnau", "Tigers", "LAN"), ("Rapperswil", "Lakers", "RAP"),
                   ("Kloten", "Flyers", "KLO"), ("Ajoie", "Jurassians", "AJO"))),
    "DEL": dict(route="europe", name="Deutsche Eishockey Liga",
                games=52, window=((9, 15), (3, 10)), points="3pt",
                series_wins=4, par=70, goals=3.05, trophy="DEL Championship",
                clubs=_clubs(
                    ("Berlin", "Polar Bears", "BER"), ("Munich", "Red Bulls", "MUN"),
                    ("Mannheim", "Eagles", "MAN"), ("Cologne", "Sharks", "COL"),
                    ("Ingolstadt", "Panthers", "ING"), ("Wolfsburg", "Grizzlys", "WOL"),
                    ("Bremerhaven", "Penguins", "BRE"), ("Straubing", "Tigers", "STR"),
                    ("Nuremberg", "Ice Tigers", "NUR"), ("Dusseldorf", "Metro Stars", "DUS"),
                    ("Iserlohn", "Roosters", "ISE"), ("Augsburg", "Panthers", "AUG"),
                    ("Schwenningen", "Wild Wings", "SCH"), ("Frankfurt", "Lions", "FRA"))),
}
# --- Lane E v102: prospect-depth leagues -----------------------------------
# EHM produces prospects from a deep league pyramid; until now only the
# top junior/college/Euro leagues existed here, so every depth kid was
# either in a top league or nowhere. These second-tier/junior/minor
# leagues are where the prospect_world depth cohorts actually play.
# Clubs are fictional city/name stand-ins (same licensing stance as the
# leagues above), generated deterministically from city pools so the
# catalogue stays compact. par mirrors prospect_development
# LEAGUE_ENVIRONMENTS for the same codes. All default to view-only
# detail (sim_detail_levels); enhanced is a per-league user upgrade.
def _gen_clubs(cities, names, used=()):
    rows = []
    used = set(used)
    for i, city in enumerate(cities):
        abbr = "".join(w[0] for w in city.replace("-", " ").split())[:3].upper()
        if len(abbr) < 3:
            abbr = (city.replace(" ", "")[:3]).upper()
        base, n = abbr, 2
        while abbr in used:
            abbr = f"{base[:2]}{n}"
            n += 1
        used.add(abbr)
        rows.append((city, names[i % len(names)], abbr))
    return _clubs(*rows)


_LEAGUE_EXTRA = {
    "CJHL": dict(route="juniors", name="Canadian Junior Hockey League",
                 games=58, window=((9, 15), (3, 10)), points="2pt",
                 series_wins=4, par=58, goals=3.40, trophy="Centennial Cup",
                 clubs=_gen_clubs(
                     ["Penticton", "Brooks", "Estevan", "Truro", "Collingwood",
                      "Salmon Arm", "Flin Flon", "Yarmouth", "Oakville",
                      "Nanaimo", "Humboldt", "Summerside", "Grande Prairie",
                      "Melfort", "Trenton", "Camrose"],
                     ["Vees", "Bandits", "Bruins", "Bearcats", "Blues",
                      "Silverbacks", "Bombers", "Mariners", "Blades",
                      "Clippers", "Broncos", "Capitals", "Storm",
                      "Mustangs", "Golden Hawks", "Kodiaks"])),
    "NAHL": dict(route="juniors", name="North American Hockey League",
                 games=60, window=((9, 15), (4, 1)), points="2pt",
                 series_wins=3, par=57, goals=3.20, trophy="Robertson Cup",
                 clubs=_gen_clubs(
                     ["Fairbanks", "Anchorage", "Austin", "Bismarck",
                      "Amarillo", "Odessa", "Shreveport", "Corpus Christi",
                      "Janesville", "Springfield", "Aberdeen", "Minot",
                      "Topeka", "Johnstown", "Maine", "New Jersey"],
                     ["Ice Dogs", "Wolverines", "Bruins", "Bobcats",
                      "Wranglers", "Jackalopes", "Mudbugs", "IceRays",
                      "Jets", "Jr. Blues", "Wings", "Minotauros",
                      "Pilots", "Tomahawks", "Nordiques", "Titans"])),
    "J20": dict(route="juniors", name="J20 Nationell (Sweden)",
                games=45, window=((9, 15), (3, 10)), points="3pt",
                series_wins=3, par=58, goals=3.30, trophy="J20 Championship",
                clubs=_gen_clubs(
                    ["Stockholm", "Gothenburg", "Malmo", "Linkoping",
                     "Jonkoping", "Karlstad", "Orebro", "Lulea",
                     "Skelleftea", "Vaxjo", "Rogle", "Farjestad",
                     "Brynäs", "Timra", "Modo", "Leksand"],
                    ["Juniors"] * 16)),
    "U20FIN": dict(route="juniors", name="U20 SM-sarja (Finland)",
                   games=50, window=((9, 10), (3, 10)), points="3pt",
                   series_wins=3, par=57, goals=3.25,
                   trophy="U20 Championship",
                   clubs=_gen_clubs(
                       ["Helsinki", "Tampere", "Turku", "Oulu", "Jyvaskyla",
                        "Kuopio", "Lahti", "Rauma", "Pori", "Vaasa",
                        "Lappeenranta", "Hameenlinna", "Espoo", "Mikkeli",
                        "Kouvola", "Joensuu"],
                       ["Juniors"] * 16)),
    "MHL": dict(route="juniors", name="MHL (Russia junior)",
                games=54, window=((9, 5), (3, 10)), points="2pt",
                series_wins=4, par=59, goals=3.10, trophy="Kharlamov Cup",
                clubs=_gen_clubs(
                    ["Moscow", "St. Petersburg", "Kazan", "Ufa",
                     "Magnitogorsk", "Omsk", "Novosibirsk", "Yaroslavl",
                     "Chelyabinsk", "Yekaterinburg", "Nizhny Novgorod",
                     "Minsk", "Astana", "Khabarovsk", "Vladivostok",
                     "Tolyatti"],
                    ["Juniors"] * 16)),
    "CZE-U20": dict(route="juniors", name="Czech U20 Extraliga",
                    games=52, window=((9, 10), (3, 10)), points="3pt",
                    series_wins=3, par=56, goals=3.20,
                    trophy="U20 Championship",
                    clubs=_gen_clubs(
                        ["Prague", "Brno", "Ostrava", "Plzen", "Liberec",
                         "Pardubice", "Hradec Kralove", "Ceske Budejovice",
                         "Karlovy Vary", "Olomouc", "Zlin", "Kladno",
                         "Litvinov", "Trinec"],
                        ["Juniors"] * 14)),
    "CZE": dict(route="europe", name="Czech Extraliga",
                games=52, window=((9, 15), (3, 5)), points="3pt",
                series_wins=4, par=68, goals=2.90, trophy="Masaryk Cup",
                clubs=_gen_clubs(
                    ["Prague", "Brno", "Ostrava", "Plzen", "Liberec",
                     "Pardubice", "Hradec Kralove", "Ceske Budejovice",
                     "Karlovy Vary", "Olomouc", "Zlin", "Kladno",
                     "Litvinov", "Trinec"],
                    ["Spartans", "Comets", "Riders", "Indians", "Tigers",
                     "Dynamo", "Mountfield", "Motors", "Energy", "Roosters",
                     "Berani", "Knights", "Chemists", "Steelers"])),
    "SVK": dict(route="europe", name="Slovak Extraliga",
                games=50, window=((9, 15), (3, 5)), points="3pt",
                series_wins=4, par=66, goals=3.00, trophy="Slovak Championship",
                clubs=_gen_clubs(
                    ["Bratislava", "Kosice", "Banska Bystrica", "Zvolen",
                     "Nitra", "Trencin", "Poprad", "Zilina", "Michalovce",
                     "Nove Zamky", "Liptovsky Mikulas", "Spisska Nova Ves"],
                    ["Eagles", "Steelers", "Barons", "Knights", "Corgons",
                     "Dukla", "Kamzici", "Wolves", "Dukla", "Bulls",
                     "Liptaci", "Rysy"])),
    "ICEHL": dict(route="europe", name="ICE Hockey League",
                  games=48, window=((9, 15), (3, 5)), points="3pt",
                  series_wins=4, par=66, goals=3.10, trophy="ICEHL Championship",
                  clubs=_gen_clubs(
                      ["Vienna", "Salzburg", "Klagenfurt", "Linz",
                       "Innsbruck", "Graz", "Villach", "Dornbirn",
                       "Bolzano", "Bruneck", "Ljubljana", "Budapest",
                       "Bratislava", "Fehervar"],
                      ["Capitals", "Red Bulls", "Athletic", "Black Wings",
                       "Sharks", "99ers", "Eagles", "Bulldogs", "Foxes",
                       "Wolves", "Olimpija", "Academy", "Capitals",
                       "Devils"])),
    "Allsvenskan": dict(route="europe", name="HockeyAllsvenskan (Sweden 2)",
                        games=52, window=((9, 20), (3, 10)), points="3pt",
                        series_wins=4, par=64, goals=2.90,
                        trophy="Allsvenskan Championship",
                        clubs=_gen_clubs(
                            ["Stockholm", "Sodertalje", "Vasteras", "Uppsala",
                             "Karlskoga", "Ostersund", "Tingsryd", "Vimmerby",
                             "Kalmar", "Nybro", "Mora", "Oskarshamn",
                             "Bjorkloven", "Modo"],
                            ["AIK", "SSK", "VIK", "Almtuna", "BIK", "OIK",
                             "TAIF", "VH", "KHC", "Vikings", "Mora", "IKO",
                             "Loven", "Modo"])),
    "Mestis": dict(route="europe", name="Mestis (Finland 2)",
                   games=52, window=((9, 15), (3, 10)), points="3pt",
                   series_wins=4, par=62, goals=3.05,
                   trophy="Mestis Championship",
                   clubs=_gen_clubs(
                       ["Vantaa", "Imatra", "Joensuu", "Kajaani", "Rovaniemi",
                        "Helsinki", "Turku", "Kokkolan", "Iisalmi", "Forssa",
                        "Heinola", "Keuruu"],
                       ["Kiekko", "Kettera", "Kiekko-Pojat", "Hokki",
                        "RoKi", "Jokerit", "TuTo", "Hermes", "IPK", "FPS",
                        "Peliitat", "KeuPa"])),
    "VHL": dict(route="europe", name="VHL (Russia 2)",
                games=56, window=((9, 5), (3, 15)), points="2pt",
                series_wins=4, par=65, goals=2.85, trophy="Petrov Cup",
                clubs=_gen_clubs(
                    ["St. Petersburg", "Moscow", "Tolyatti", "Krasnoyarsk",
                     "Novokuznetsk", "Tyumen", "Khanty-Mansiysk", "Penza",
                     "Voronezh", "Chelyabinsk", "Almetyevsk", "Neftokamsk",
                     "Perm", "Ryazan", "Tambov", "Barnaul"],
                    ["SKA-Neva", "Zvezda", "Lada", "Sokol", "Metallurg",
                     "Rubin", "Yugra", "Dizel", "Buran", "Chelmet",
                     "Neftyanik", "Toros", "Molot", "Ryazan", "Tambov",
                     "Dynamo"])),
    "ECHL": dict(route="minor", name="ECHL",
                 games=72, window=((10, 15), (4, 15)), points="2pt",
                 series_wins=4, par=62, goals=3.25, trophy="Kelly Cup",
                 clubs=_gen_clubs(
                     ["Toledo", "Fort Wayne", "Kalamazoo", "Cincinnati",
                      "Indy", "Wheeling", "Reading", "Maine", "Norfolk",
                      "Greenville", "Jacksonville", "Orlando", "Florida",
                      "Atlanta", "Kansas City", "Allen", "Tulsa",
                      "Wichita", "Rapid City", "Utah", "Idaho", "Tahoe",
                      "Savannah", "Bloomington"],
                     ["Walleye", "Komets", "Wings", "Cyclones", "Fuel",
                      "Nailers", "Royals", "Mariners", "Admirals", "Swamp Rabbits",
                      "Icemen", "Solar Bears", "Everblades", "Gladiators",
                      "Mavericks", "Americans", "Oilers", "Thunder",
                      "Rush", "Grizzlies", "Steelheads", "Knight Monsters",
                      "Ghost Pirates", "Bison"])),
}
LEAGUES.update(_LEAGUE_EXTRA)
for _code, _row in MORE_LEAGUES.items():
    LEAGUES[_code] = dict(
        {k: _row[k] for k in ("route", "name", "games", "window", "points",
                              "series_wins", "goals", "trophy")},
        par=_row["env"]["par"] + PAR_OFFSET, added=True,
        clubs=_gen_clubs(*map(list, zip(*_row["clubs"]))))
del _LEAGUE_EXTRA


def _bring_up_to_date(code: str, renamed: str, joined: str) -> None:
    clubs = LEAGUES[code]["clubs"]
    by_id = {c["id"]: c for c in clubs}
    known = {cid for cid, _city, _name in _rows(renamed)}
    for cid, city, name in _rows(renamed):
        by_id[cid].update(city=city, name=name)
    new = _rows(joined)
    for club in _gen_clubs([c for _i, c, _n in new],
                           [n for _i, _c, n in new], by_id) if new else ():
        clubs.append({**club, "joined": True})
        known.add(club["id"])
    abroad = LEAGUES[code]["route"] == "europe"
    for club in clubs:
        # "Frolunda HC", not "Gothenburg Frolunda HC"; clubs abroad that
        # have no row above are still "City Nickname".
        club["full"] = club["name"] if abroad and club["id"] in known \
            else f"{club['city']} {club['name']}"


for _code, (_old, _new) in CLUBS_2026.items():
    _bring_up_to_date(_code, _old, _new)


def _season_clubs(ls, code: str) -> List[Dict[str, str]]:
    """The clubs playing this season. One added to the game while a
    career's season is under way starts in the next one."""
    return [c for c in LEAGUES[code]["clubs"] if c["id"] in ls["standings"]]


def _season_ids(ls, code: str) -> List[str]:
    return [c["id"] for c in _season_clubs(ls, code)]


def playoff_places(code: str) -> int:
    return PLAYOFF_CLUBS.get(code, 8)

_CHL = ("OHL", "WHL", "QMJHL")
_CLUB_INDEX = {code: {c["id"]: c for c in spec["clubs"]}
               for code, spec in LEAGUES.items()}
_SCHEDULE_CACHE: Dict[Tuple[str, int, int, tuple], List[Dict[str, Any]]] = {}
_FIXTURES_BY_DATE: Dict[Tuple[str, int, int, tuple],
                        Dict[str, List[Dict[str, Any]]]] = {}


def _club(league, code: str, club_id: str) -> Dict[str, Any]:
    """Club row for display. In a fictional universe the city, name and
    full name are invented; the id never changes."""
    row = _CLUB_INDEX[code][club_id]
    invented = _invented(league, code)
    if invented is None:
        return row
    return {**row, **invented["clubs"][club_id]}


def _trophy(league, code: str) -> str:
    return (_invented(league, code) or LEAGUES[code])["trophy"]


def _label(league, code: str) -> str:
    """Short league name for display: the code, unless invented.

    The Memorial Cup spans leagues, so it has no entry in LEAGUES and no
    invented name: it is shown as it is."""
    if code not in LEAGUES:
        return code
    invented = _invented(league, code)
    return code if invented is None else invented["short"]


def league_name(league, code: str) -> str:
    return (_invented(league, code) or LEAGUES[code])["name"]


def _invented(league, code: str):
    from universe_packs import prospect_league_seed
    seed = prospect_league_seed(league)
    return None if seed is None else _invented_names(seed)[code]


@lru_cache(maxsize=4)
def _invented_names(seed: str) -> Dict[str, Any]:
    from universe_packs import fictional_prospect_leagues
    return fictional_prospect_leagues(seed, LEAGUES)


def league_codes(route: Optional[str] = None) -> List[str]:
    return [c for c, s in LEAGUES.items()
            if route is None or s["route"] == route]


# ---------------------------------------------------------------------------
# Small helpers (duck-typed, never raise)
# ---------------------------------------------------------------------------

def _season_of(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def _overall(player) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        try:
            return float(getattr(player, "overall", 60) or 60)
        except Exception:
            return 60.0


def _name(player) -> str:
    n = getattr(player, "full_name", "") or ""
    if n:
        return str(n)
    return (f"{getattr(player, 'first_name', '')} "
            f"{getattr(player, 'last_name', '')}").strip() or "Prospect"


def _is_goalie(player) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


def _human(team) -> bool:
    try:
        from game_classes import is_human_managed
        return bool(is_human_managed(team))
    except Exception:
        return bool(getattr(team, "is_user_team", False)
                    or getattr(team, "is_human_managed", False))


def _nhl_teams(league) -> List[Any]:
    out = []
    for t in getattr(league, "teams", None) or []:
        if str(getattr(t, "league_name", "National Hockey League")
               ) == "American Hockey League":
            continue
        try:
            if int(getattr(t, "league_level", 1) or 1) == 2:
                continue
        except Exception:
            pass
        out.append(t)
    return out


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    limit = math.exp(-min(lam, 12.0))
    k, p = 0, 1.0
    while p > limit:
        k += 1
        p *= rng.random()
    return k - 1


def _window_dates(code: str, season: int) -> Tuple[date, date]:
    (sm, sd), (em, ed) = LEAGUES[code]["window"]
    start = date(season, sm, sd) if sm >= 7 else date(season + 1, sm, sd)
    end = date(season + 1, em, ed) if em < 7 else date(season, em, ed)
    return start, end


def _playoff_start(code: str, season: int) -> date:
    _s, end = _window_dates(code, season)
    return end + timedelta(days=3)


def _round_span(code: str) -> int:
    """Days reserved per playoff round (series + rest before next)."""
    wins = LEAGUES[code]["series_wins"]
    if wins == 1:
        return 7 if code == "NCAA" else 4
    return int(round((2 * wins - 1) * 1.5)) + 2   # b7 -> 13, b5 -> 10


def _series_game_date(code: str, season: int, rnd: int, game_idx: int) -> date:
    start = _playoff_start(code, season) + timedelta(
        days=rnd * _round_span(code))
    if LEAGUES[code]["series_wins"] == 1:
        return start
    return start + timedelta(days=int(round(game_idx * 1.5)))


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def ensure_state(league) -> Dict[str, Any]:
    """Pipeline-leagues state inside revolutionary_state (persisted)."""
    try:
        import revolutionary_systems as _rs
        root = _rs.ensure_state(league)
    except Exception:
        root = getattr(league, "revolutionary_state", None)
        if not isinstance(root, dict):
            root = {}
            try:
                league.revolutionary_state = root
            except Exception:
                pass
    st = root.get("pipeline_leagues")
    if not isinstance(st, dict) or st.get("version") != VERSION:
        base_seed = 20261223
        pipe = root.get("pipeline")
        if isinstance(pipe, dict) and pipe.get("base_seed"):
            base_seed = int(pipe["base_seed"])
        st = {"version": VERSION, "base_seed": base_seed,
              "last_advance": None, "season": None, "seasons": {},
              "history": [], "news_queue": [],
              "metrics": {"games": 0, "playoff_games": 0, "champions": 0,
                          "awards": 0, "inbox": 0, "assignments": 0}}
        root["pipeline_leagues"] = st
    st.setdefault("seasons", {})
    st.setdefault("history", [])
    st.setdefault("news_queue", [])
    st.setdefault("metrics", {})
    return st


def _fresh_record() -> Dict[str, Any]:
    return {"gp": 0, "w": 0, "l": 0, "otw": 0, "otl": 0, "rw": 0,
            "pts": 0, "gf": 0, "ga": 0, "hw": 0, "hl": 0, "aw": 0,
            "al": 0, "last10": [], "streak": ""}


def _base_strength(state, code: str, season: int, club_id: str) -> float:
    """Seeded club strength around par; pure function, not persisted."""
    rng = random.Random(
        f"pipeline-club-{state['base_seed']}-{season}-{code}-{club_id}")
    par = float(LEAGUES[code]["par"])
    return round(max(par - 5.0, min(par + 5.0, rng.gauss(par, 2.3))), 2)


def ensure_season(league, season: int) -> Dict[str, Any]:
    """Season bucket (standings/brackets per league), created lazily.

    Only the current and previous season buckets are kept; champions
    and awards live on in the capped history.
    """
    state = ensure_state(league)
    seasons = state["seasons"]
    key = str(int(season))
    bucket = seasons.get(key)
    if isinstance(bucket, dict) and isinstance(bucket.get("leagues"), dict) \
            and len(bucket["leagues"]) >= len(LEAGUES):
        # Fast path: this runs per player-game-context lookup.
        state["season"] = int(season)
        return bucket
    if not isinstance(bucket, dict):
        _record_quiet_champions(league, state, int(season) - 1)
        bucket = {"season": int(season), "leagues": {}, "memorial": None}
        seasons[key] = bucket
    for code in LEAGUES:
        ls = bucket["leagues"].get(code)
        if not isinstance(ls, dict):
            ls = {"standings": {c["id"]: _fresh_record()
                                for c in LEAGUES[code]["clubs"]},
                  "strengths": {}, "strength_epoch": None,
                  "processed_through": None, "results": [], "played": 0,
                  "reg_done": False, "awards": [], "playoffs": None,
                  "champion": None, "runner_up": None}
            bucket["leagues"][code] = ls
        begun = (_last_day(league, state)
                 >= _window_dates(code, int(season))[0])
        for c in LEAGUES[code]["clubs"]:
            if c["id"] not in ls["standings"]:
                if c.get("joined") and begun:
                    continue
                ls["standings"][c["id"]] = _fresh_record()
            if c["id"] not in ls["strengths"]:
                ls["strengths"][c["id"]] = _base_strength(
                    state, code, int(season), c["id"])
    for old in [k for k in seasons if int(k) < int(season) - 1]:
        seasons.pop(old, None)
    state["season"] = int(season)
    return bucket


def _record_quiet_champions(league, state, season: int) -> None:
    """Put the champions of the leagues nobody simmed game by game into
    the history, once their season is over."""
    if str(season) not in state["seasons"]:
        return
    import managed_leagues
    for code in LEAGUES:
        if managed_leagues.is_real(league, code):
            continue    # league_playoffs keeps its champions
        ls = _league_state(league, code, season)[2]
        if ls.get("champion") or ls.get("reg_done"):
            continue    # simmed: _crown_champion keeps the record
        _start, end = _window_dates(code, season)
        champ = next((r for r in _view_only_rows(league, code, season, end)
                      if r["champion"]), None)
        if champ is None:
            continue
        ls["champion"] = champ["club"]
        state["history"].append(
            {"season": season, "league": code, "kind": "champion",
             "label": _trophy(league, code), "club": champ["club"],
             "club_name": champ["full"], "runner_up": None,
             "date": end.isoformat()})
    del state["history"][:-_HISTORY_CAP]


def record_champion(league, code: str, club: str, runner_up: str,
                    on_date: date) -> None:
    """A league with its own clubs crowned a champion."""
    state = ensure_state(league)
    state["history"].append(
        {"season": int(league.season_year), "league": code,
         "kind": "champion", "label": _trophy(league, code), "club": club,
         "club_name": club, "runner_up": runner_up,
         "date": on_date.isoformat()})
    del state["history"][:-_HISTORY_CAP]


def _last_day(league, state) -> date:
    """The last day these leagues were played to; before the first, the
    start of the league's season."""
    try:
        return date.fromisoformat(str(state.get("last_advance")))
    except ValueError:
        return date(int(getattr(league, "season_year", 0)
                        or date.today().year), 9, 1)


def _league_state(league, code: str, season: Optional[int] = None):
    state = ensure_state(league)
    if season is None:
        season = state.get("season")
        if season is None:
            season = getattr(league, "season_year", None) \
                or _season_of(_last_day(league, state))
    bucket = ensure_season(league, int(season))
    return state, bucket, bucket["leagues"][code]


# ---------------------------------------------------------------------------
# Schedule (deterministic, regenerated, cached -- never persisted)
# ---------------------------------------------------------------------------

def schedule(code: str, season: int, base_seed: int,
             club_ids=None) -> List[Dict[str, Any]]:
    """Full regular-season fixture list for one league/season.

    Circle-method round robin repeated (fixtures reversed on alternate
    cycles) until every club has its target game count; rounds are
    matchdays spread evenly over the league window (NCAA Fri/Sat). With
    an odd number of clubs one sits out each round, and more rounds are
    played to make up for it. ``club_ids``: this season's clubs, when the
    league has since grown.
    """
    spec = LEAGUES[code]
    clubs = list(club_ids or (c["id"] for c in spec["clubs"]))
    key = (code, int(season), int(base_seed), tuple(clubs))
    cached = _SCHEDULE_CACHE.get(key)
    if cached is not None:
        return cached
    rng = random.Random(f"pipeline-sched-{base_seed}-{season}-{code}")
    order = clubs[:]
    rng.shuffle(order)
    rounds_needed = int(spec["games"])
    if len(order) % 2:
        rounds_needed = math.ceil(rounds_needed * len(order)
                                  / (len(order) - 1))
        order.append(None)
    n = len(order)
    # One circle cycle = n-1 rounds, everyone plays everyone once.
    cycle: List[List[Tuple[str, str]]] = []
    ring = order[:]
    for _ in range(n - 1):
        pairs = []
        for i in range(n // 2):
            if None not in (ring[i], ring[n - 1 - i]):
                pairs.append((ring[i], ring[n - 1 - i]))
        cycle.append(pairs)
        ring = [ring[0], ring[-1]] + ring[1:-1]
    fixtures: List[List[Tuple[str, str]]] = []
    cyc = 0
    while len(fixtures) < rounds_needed:
        for pairs in cycle:
            if len(fixtures) >= rounds_needed:
                break
            if cyc % 2 == 1:
                pairs = [(a, h) for h, a in pairs]
            fixtures.append(pairs)
        cyc += 1
    start, end = _window_dates(code, season)
    if code == "NCAA":
        cands = []
        d = start
        while d <= end:
            if d.weekday() in (4, 5):      # Fri/Sat
                cands.append(d)
            d += timedelta(days=1)
        dates = [cands[min(len(cands) - 1,
                            int(round(i * (len(cands) - 1)
                                      / max(1, rounds_needed - 1))))]
                 for i in range(rounds_needed)]
    else:
        span = (end - start).days
        dates = [start + timedelta(
            days=int(round(i * span / max(1, rounds_needed - 1))))
            for i in range(rounds_needed)]
    out: List[Dict[str, Any]] = []
    for r, pairs in enumerate(fixtures):
        for j, (home, away) in enumerate(pairs):
            out.append({"id": f"{code}-{season}-R{r}G{j}",
                        "date": dates[r].isoformat(), "round": r,
                        "home": home, "away": away, "playoff": False})
    _SCHEDULE_CACHE[key] = out
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for f in out:
        by_date.setdefault(f["date"], []).append(f)
    _FIXTURES_BY_DATE[key] = by_date
    if len(_SCHEDULE_CACHE) > 60:
        old = next(iter(_SCHEDULE_CACHE))
        _SCHEDULE_CACHE.pop(old, None)
        _FIXTURES_BY_DATE.pop(old, None)
    return out


def _fixtures_on(code: str, season: int, base_seed: int,
                 on_date: date, club_ids) -> List[Dict[str, Any]]:
    schedule(code, season, base_seed, club_ids)
    return _FIXTURES_BY_DATE.get(
        (code, int(season), int(base_seed), tuple(club_ids)),
        {}).get(on_date.isoformat(), [])


# ---------------------------------------------------------------------------
# Club assignment from the prospect pool
# ---------------------------------------------------------------------------

_ROLE_WEIGHT = {"star": 1.0, "top": 0.85, "middle": 0.6,
                "depth": 0.35, "scratch": 0.15}


def detail_for(league, code: str, app=None) -> str:
    """EHM detail level for a prospect league (sim_detail_levels).

    Resolution: gm.sim_detail (user setting, saved with the career;
    app is the GameManager in the live tick, or carries one) >
    revolutionary_state['league_detail'] override (headless/MP host)
    > view_only default. Never raises. A league whose clubs are in the
    career plays its own games, so here it only keeps prospects' stats.
    """
    import managed_leagues
    if managed_leagues.is_real(league, code):
        return "background"
    try:
        from sim_detail_levels import prospect_detail_for
        sim_detail = None
        for holder in (app, getattr(app, "game_manager", None)):
            sd = getattr(holder, "sim_detail", None)
            if isinstance(sd, dict) and sd:
                sim_detail = sd
                break
        overrides = None
        root = getattr(league, "revolutionary_state", None)
        if isinstance(root, dict):
            ov = root.get("league_detail")
            if isinstance(ov, dict):
                overrides = ov
        return prospect_detail_for(code, sim_detail, overrides)
    except Exception:
        return "view_only"


def set_detail_override(league, code: str, level: str) -> str:
    """Persist a per-league detail override in revolutionary_state
    (rides the save + MP host snapshot). Returns the normalized level.
    The Settings UI writes gm.sim_detail instead; this is the
    headless/host path and the fallback when no gm is attached."""
    from sim_detail_levels import normalize_prospect_level
    lvl = normalize_prospect_level(level)
    try:
        import revolutionary_systems as _rs
        root = _rs.ensure_state(league)
    except Exception:
        root = getattr(league, "revolutionary_state", None)
        if not isinstance(root, dict):
            root = {}
            league.revolutionary_state = root
    ov = root.get("league_detail")
    if not isinstance(ov, dict):
        ov = {}
        root["league_detail"] = ov
    ov[code] = lvl
    return lvl


_TRACKED_CACHE: Dict[int, Any] = {}


def _tracked_players(league) -> List[Tuple[Any, Any, Dict[str, Any]]]:
    """(team, player, pipeline_state) on external routes, sorted so
    assignment order is identical day-by-day and in catch-up.

    Lane E v102: unowned prospect-world players (world pool, draft
    pool, undrafted pool) are tracked too, with team=None -- in EHM
    the junior/Euro clubs' rosters are mostly unowned kids, and club
    strength/awards/tables must see them, not just NHL-owned rights.
    """
    # Cache: weekly refreshes + daily assign_clubs iterate the whole
    # world; rebuilding+sorting 4k rows each time dominated view-only
    # cost. The fingerprint is who is where: each man, his route and league.
    teams = _nhl_teams(league)

    def _where(group):
        rows = []
        for p in group or ():
            st = getattr(p, "pipeline_state", None)
            rows.append((id(p), st.get("route"), st.get("league"))
                        if isinstance(st, dict) else id(p))
        return hash(tuple(rows))

    fingerprint = (
        _where(getattr(league, "prospect_world_pool", None)),
        _where(getattr(league, "draft_prospects", None)),
        _where(getattr(league, "undrafted_pool", None)),
        *(_where([*(getattr(t, "ahl_roster", None) or ()),
                  *(getattr(t, "prospects", None) or ())]) for t in teams))
    cached = _TRACKED_CACHE.get(id(league))
    if cached is not None and cached[0] == fingerprint:
        return cached[1]
    rows = []
    seen = set()
    for team in teams:
        for list_name in ("ahl_roster", "prospects"):
            for p in list(getattr(team, list_name, []) or []):
                st = getattr(p, "pipeline_state", None)
                if not isinstance(st, dict):
                    continue
                if st.get("route") in EXTERNAL_ROUTES \
                        and st.get("league") in LEAGUES:
                    rows.append((team, p, st))
                    seen.add(id(p))
    for attr in ("prospect_world_pool", "draft_prospects",
                 "undrafted_pool"):
        for p in list(getattr(league, attr, None) or []):
            if id(p) in seen:
                continue
            st = getattr(p, "pipeline_state", None)
            if not isinstance(st, dict):
                continue
            if st.get("route") in EXTERNAL_ROUTES \
                    and st.get("league") in LEAGUES:
                rows.append((None, p, st))
                seen.add(id(p))
    rows.sort(key=lambda r: (str(getattr(r[0], "team_name", "") or ""),
                             str(getattr(r[1], "id", ""))))
    _TRACKED_CACHE.clear()
    _TRACKED_CACHE[id(league)] = (fingerprint, rows)
    return rows


def _club_loads(league, code: str) -> Dict[str, float]:
    loads = {c["id"]: 0.0
             for c in _season_clubs(_league_state(league, code)[2], code)}
    par = float(LEAGUES[code]["par"])
    for _team, p, st in _tracked_players(league):
        if st.get("league") != code:
            continue
        club = st.get("club")
        if club in loads:
            loads[club] += max(0.2, (_overall(p) - par + 8.0) / 8.0) \
                * _ROLE_WEIGHT.get(st.get("role"), 0.6)
    return loads


def assign_club(league, player, st: Dict[str, Any]) -> Optional[str]:
    """Assign (or recall) the player's club in his current league.

    A club he already belongs to in this league is kept (continuity
    across seasons, loans and promotions); a new assignment goes to
    the club with the lightest tracked-prospect load, hash-jittered
    so equal loads do not stack every prospect on one club.
    """
    code = st.get("league")
    if code not in LEAGUES or st.get("route") not in EXTERNAL_ROUTES:
        return None
    kept = st.get("club")
    _by = st.get("club_by_league")
    if kept and isinstance(_by, dict) and _by.get(code) == kept \
            and kept in _CLUB_INDEX[code]:
        # A career can have been saved under the club's older name.
        st["club_name"] = _club(league, code, kept)["full"]
        return kept
    by_league = st.get("club_by_league")
    if not isinstance(by_league, dict):
        by_league = {}
        st["club_by_league"] = by_league
    club = by_league.get(code)
    if club not in _CLUB_INDEX[code]:
        # An explicit club label from elsewhere in the game wins.
        label = str(getattr(player, "pipeline_club", "") or "").strip()
        for c in LEAGUES[code]["clubs"]:
            if label and label.lower() in (c["id"].lower(),
                                           c["full"].lower(),
                                           c["city"].lower()):
                club = c["id"]
                break
    if club not in _CLUB_INDEX[code]:
        loads = _club_loads(league, code)
        pid = getattr(player, "id", 0) or (
            f"{_name(player)}-{getattr(player, 'birthdate', '')}")

        def score(cid: str) -> float:
            jitter = random.Random(
                f"pipeline-assign-{pid}-{code}-{cid}").random() * 0.35
            return loads.get(cid, 0.0) + jitter

        club = min(loads, key=score)
        state = ensure_state(league)
        state["metrics"]["assignments"] = \
            int(state["metrics"].get("assignments", 0)) + 1
    by_league[code] = club
    st["club"] = club
    st["club_name"] = _club(league, code, club)["full"]
    return club


def assign_clubs(league) -> int:
    """Assign every external-route tracked player a club. Returns n."""
    n = 0
    for _team, p, st in _tracked_players(league):
        if assign_club(league, p, st):
            n += 1
    return n


def club_for_player(league, player) -> Optional[Dict[str, Any]]:
    st = getattr(player, "pipeline_state", None)
    if not isinstance(st, dict):
        return None
    club = assign_club(league, player, st)
    if not club:
        return None
    code = st["league"]
    return {"league": code, **_club(league, code, club)}


# ---------------------------------------------------------------------------
# Strength / form / context
# ---------------------------------------------------------------------------

def _refresh_strengths(league, bucket, season: int, epoch: int,
                       codes=None):
    """Weekly strength snapshot: seeded base + capped pool contribution."""
    state = ensure_state(league)
    wanted = set(codes) if codes is not None else None
    contrib: Dict[Tuple[str, str], float] = {}
    for _team, p, st in _tracked_players(league):
        code = st.get("league")
        if wanted is not None and code not in wanted:
            continue
        club = assign_club(league, p, st)
        if not club:
            continue
        par = float(LEAGUES[code]["par"])
        if _team is None and getattr(p, "world_track", "") == "depth":
            # Depth rank-and-file: grade/age approximation instead of
            # overall_rating() per player (world-scale perf; their
            # capped contribution is small either way).
            approx = {"A+": 68, "A": 65, "A-": 62, "B+": 60, "B": 57,
                      "B-": 54, "C+": 51, "C": 48, "C-": 45, "D": 40,
                      "F": 36}.get(
                          str(getattr(p, "potential_grade", "C")), 48)
            approx += max(0, int(getattr(p, "age", 18) or 18) - 18) * 2
            edge = max(-6.0, min(10.0, approx - par))
        else:
            edge = max(-6.0, min(10.0, _overall(p) - par))
        weight = _ROLE_WEIGHT.get(st.get("role"), 0.6)
        if _is_goalie(p):
            weight *= 1.6
        if int(st.get("injury_days", 0) or 0) > 0:
            weight *= 0.25
        key = (code, club)
        contrib[key] = contrib.get(key, 0.0) + edge * weight * 0.16
    for code in (codes if codes is not None else LEAGUES):
        ls = bucket["leagues"][code]
        if ls.get("strength_epoch") == epoch:
            continue
        for c in _season_clubs(ls, code):
            cid = c["id"]
            bonus = max(-1.5, min(2.5, contrib.get((code, cid), 0.0)))
            ls["strengths"][cid] = round(
                _base_strength(state, code, season, cid) + bonus, 2)
        ls["strength_epoch"] = epoch


def _form_pct(rec: Dict[str, Any], code: str) -> float:
    last = rec.get("last10") or []
    if not last:
        return 0.5
    max_pts = 3 if LEAGUES[code]["points"] == "3pt" else 2
    got = sum({"W": max_pts, "OTW": 2,
               "OTL": 1, "L": 0}.get(x, 0) for x in last)
    return got / (max_pts * len(last))


def _context_factor(ls, code: str, club: str, st, on_date: date) -> float:
    """Bounded development/form context for one player, 0.92..1.10."""
    rec = (ls.get("standings") or {}).get(club) or _fresh_record()
    gp = int(rec.get("gp", 0) or 0)
    # Shrink early-season form toward neutral: 5 games is noise.
    shrink = min(1.0, gp / 15.0)
    form = 0.5 + (_form_pct(rec, code) - 0.5) * shrink
    factor = 0.96 + 0.08 * form                     # 0.96..1.04 by form
    par = float(LEAGUES[code]["par"])
    strength = float((ls.get("strengths") or {}).get(club, par))
    factor += max(-0.02, min(0.02, (strength - par) * 0.004))
    # Honours boost: a title/award season carries into development
    # for ~60 days, then it is just a line on the resume.
    boost_until = st.get("honour_boost_until")
    if boost_until:
        try:
            if on_date <= date.fromisoformat(str(boost_until)):
                factor += 0.03
        except Exception:
            pass
    return round(max(0.92, min(1.10, factor)), 3)


def _refresh_contexts(league, bucket, season: int, on_date: date,
                      codes=None):
    """Stamp context_factor + small morale drift, weekly epoch only."""
    wanted = set(codes) if codes is not None else None
    for team, p, st in _tracked_players(league):
        code = st.get("league")
        if team is None and getattr(p, "world_track", "") == "depth":
            continue  # neutral context; morale drift is core/org only
        if wanted is not None and code not in wanted:
            # Background league: neutral context, no form/morale drift.
            st["context_factor"] = 1.0
            continue
        club = assign_club(league, p, st)
        if not club:
            continue
        ls = bucket["leagues"][code]
        factor = _context_factor(ls, code, club, st, on_date)
        st["context_factor"] = factor
        rec = ls["standings"].get(club) or {}
        st["club_form"] = round(_form_pct(rec, code), 3)
        st["club_record"] = (f"{rec.get('w', 0) + rec.get('otw', 0)}-"
                             f"{rec.get('l', 0)}-{rec.get('otl', 0)}")
        if int(st.get("injury_days", 0) or 0) <= 0:
            try:
                m = int(getattr(p, "morale", 70) or 70)
                if factor >= 1.03 and m < 88:
                    p.morale = m + 1
                elif factor <= 0.97 and m > 42:
                    p.morale = m - 1
            except Exception:
                pass


# ---------------------------------------------------------------------------
# News / inbox (shared channels with pipeline_live)
# ---------------------------------------------------------------------------

def _news(state, app, on_date: date, story: str):
    if app is not None:
        try:
            app.add_news(story)
            return
        except Exception:
            pass
        try:
            app.news_log.append({"date": on_date, "story": story})
            return
        except Exception:
            pass
    q = state.setdefault("news_queue", [])
    q.append({"date": on_date.isoformat(), "story": story})
    del q[:-100]


def _inbox(state, team, on_date: date, subject: str, body: str,
           player=None, urgent: bool = False):
    inbox = getattr(team, "inbox", None)
    if inbox is None or not hasattr(inbox, "add_message"):
        return
    try:
        from game_classes import EmailMessage
        msg = EmailMessage(
            sender="Player Development", sender_type="Staff",
            subject=subject, content=body, date_sent=on_date,
            game_date_sent=on_date, category="Development",
            is_important=urgent, is_urgent=urgent,
            priority=3 if urgent else 2,
            related_player_id=(str(getattr(player, "id", ""))
                               if player is not None else None),
            related_team=getattr(team, "team_name", None))
        inbox.add_message(msg)
        state["metrics"]["inbox"] = int(state["metrics"].get("inbox", 0)) + 1
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Game simulation + standings
# ---------------------------------------------------------------------------

def _simulate_game(state, code: str, game_id: str, home: str, away: str,
                   ls, playoff: bool = False) -> Dict[str, Any]:
    """One result, pure in (seed, game id, strength snapshot)."""
    spec = LEAGUES[code]
    par = float(spec["par"])
    hs = float((ls.get("strengths") or {}).get(home, par))
    as_ = float((ls.get("strengths") or {}).get(away, par))
    rng = random.Random(f"pipeline-game-{state['base_seed']}-{game_id}")
    base = float(spec["goals"])
    lam_h = max(0.7, min(6.5, base * math.exp((hs - as_) * 0.045 + 0.055)))
    lam_a = max(0.7, min(6.5, base * math.exp((as_ - hs) * 0.045 - 0.055)))
    hg, ag = _poisson(rng, lam_h), _poisson(rng, lam_a)
    ot = False
    shootout = False
    if hg == ag:
        ot = True
        p_home = 1.0 / (1.0 + math.exp(-(hs - as_) * 0.09))
        if rng.random() < p_home:
            hg += 1
        else:
            ag += 1
        shootout = (not playoff) and rng.random() < 0.35
    return {"home_goals": hg, "away_goals": ag, "ot": ot,
            "shootout": shootout, "home_strength": round(hs, 2),
            "away_strength": round(as_, 2)}


def _apply_result(ls, code: str, fixture: Dict[str, Any],
                  result: Dict[str, Any]):
    """Fold one regular-season result into the table."""
    home, away = fixture["home"], fixture["away"]
    hg, ag = result["home_goals"], result["away_goals"]
    three = LEAGUES[code]["points"] == "3pt"
    for cid, gf, ga, is_home in ((home, hg, ag, True),
                                 (away, ag, hg, False)):
        rec = ls["standings"].setdefault(cid, _fresh_record())
        rec["gp"] += 1
        rec["gf"] += gf
        rec["ga"] += ga
        won = gf > ga
        if won and result["ot"]:
            rec["otw"] += 1
            rec["pts"] += 2
            tag = "OTW"
        elif won:
            rec["w"] += 1
            rec["rw"] += 1
            rec["pts"] += 3 if three else 2
            tag = "W"
        elif result["ot"]:
            rec["otl"] += 1
            rec["pts"] += 1
            tag = "OTL"
        else:
            rec["l"] += 1
            tag = "L"
        if is_home:
            rec["hw" if won else "hl"] += 1
        else:
            rec["aw" if won else "al"] += 1
        rec["last10"] = (list(rec.get("last10") or []) + [tag])[-10:]
        # Streak: W/L with OT results counting as their letter.
        letter = "W" if won else "L"
        prev = str(rec.get("streak") or "")
        if prev.startswith(letter):
            try:
                rec["streak"] = f"{letter}{int(prev[1:]) + 1}"
            except Exception:
                rec["streak"] = f"{letter}1"
        else:
            rec["streak"] = f"{letter}1"


def _record_result(ls, fixture, result, extra=None):
    row = {"id": fixture["id"], "date": fixture["date"],
           "home": fixture["home"], "away": fixture["away"],
           "hg": result["home_goals"], "ag": result["away_goals"],
           "ot": bool(result["ot"]), "so": bool(result.get("shootout")),
           "playoff": bool(fixture.get("playoff"))}
    if extra:
        row.update(extra)
    ls["results"].append(row)
    del ls["results"][:-_RESULTS_CAP]
    return row


def _sorted_clubs(ls, code: str) -> List[str]:
    def key(cid: str):
        r = ls["standings"].get(cid) or _fresh_record()
        return (-int(r["pts"]), -int(r["rw"]),
                -(int(r["gf"]) - int(r["ga"])), -int(r["gf"]),
                -int(r["w"]) - int(r["otw"]), cid)
    return sorted(ls["standings"], key=key)


# ---------------------------------------------------------------------------
# Awards / honours
# ---------------------------------------------------------------------------

_FIRST = ("Alex", "Ben", "Cole", "Dylan", "Ethan", "Finn", "Gavin",
          "Hugo", "Ivan", "Jack", "Kalle", "Liam", "Milan", "Noah",
          "Oskar", "Pavel", "Quinn", "Ryan", "Sami", "Teo")
_LAST = ("Novak", "Lindqvist", "Korhonen", "Mueller", "Dubois",
         "Smith", "Johnson", "Weber", "Fischer", "Hakala", "Berg",
         "Costa", "Rossi", "Kovac", "Larsen", "Peters", "Vogel",
         "Aho", "Suter", "Brandt")


def _generated_star(state, code: str, season: int, club: str,
                    award: str) -> str:
    rng = random.Random(
        f"pipeline-star-{state['base_seed']}-{season}-{code}-{club}-{award}")
    return f"{rng.choice(_FIRST)} {rng.choice(_LAST)}"


def _award_honour(league, state, on_date: date, player, team,
                  season: int, code: str, kind: str, label: str,
                  app=None, inbox_human: bool = True):
    """Stamp an honour on a tracked player: resume, morale, dev boost."""
    st = getattr(player, "pipeline_state", None)
    if not isinstance(st, dict):
        st = {}
        try:
            player.pipeline_state = st
        except Exception:
            pass
    honours = st.get("honours")
    if not isinstance(honours, list):
        honours = []
        st["honours"] = honours
    entry = {"season": int(season), "league": code, "kind": kind,
             "label": label, "date": on_date.isoformat()}
    if entry not in honours:
        honours.append(entry)
        del honours[:-20]
    st["honour_boost_until"] = (on_date + timedelta(days=60)).isoformat()
    try:
        player.morale = min(95, int(getattr(player, "morale", 70) or 70) + 4)
    except Exception:
        pass
    if inbox_human and team is not None and _human(team):
        _inbox(state, team, on_date, f"{label}: {_name(player)}",
               f"{_name(player)} has won {label} in the {_label(league, code)} with "
               f"{st.get('club_name', 'his club')}. A title/award "
               f"season is a development accelerant -- expect a "
               f"confidence bump over the next two months.",
               player=player)


def _tracked_in_league(league, code: str):
    return [(t, p, st) for t, p, st in _tracked_players(league)
            if st.get("league") == code]


def _decide_awards(league, state, bucket, code: str, season: int,
                   on_date: date, app):
    """Regular-season awards from tracked production (or club stars)."""
    ls = bucket["leagues"][code]
    if ls.get("awards"):
        return
    tracked = _tracked_in_league(league, code)
    table = _sorted_clubs(ls, code)
    pts_pct = {}
    for cid in table:
        r = ls["standings"][cid]
        max_pts = (3 if LEAGUES[code]["points"] == "3pt" else 2) \
            * max(1, int(r["gp"]))
        pts_pct[cid] = int(r["pts"]) / max_pts
    skaters, goalies, prospects = [], [], []
    for team, p, st in tracked:
        live = st.get("live") or {}
        gp = int(live.get("gp", 0) or 0)
        if gp < 12:
            continue
        club = st.get("club")
        team_pct = pts_pct.get(club, 0.5)
        if _is_goalie(p):
            sa = int(live.get("sa", 0) or 0)
            if sa >= 250:
                sv = int(live.get("sv", 0) or 0) / sa
                goalies.append((sv + team_pct * 0.01, team, p, st,
                                f"{sv:.3f} SV% in {gp} GP"))
        else:
            pts = int(live.get("pts", 0) or 0)
            ppg = pts / gp
            skaters.append((ppg + team_pct * 0.25, team, p, st,
                            f"{pts} pts in {gp} GP"))
            if int(getattr(p, "age", 25) or 25) <= 19:
                prospects.append((ppg, team, p, st,
                                  f"{pts} pts in {gp} GP at "
                                  f"{int(getattr(p, 'age', 19))}"))
    awards = []

    def add(kind, label, pool, fallback_club_idx=0):
        if pool:
            _score, team, p, st, detail = max(pool, key=lambda r: r[0])
            club = st.get("club")
            awards.append({"kind": kind, "label": label,
                           "player": _name(p),
                           "player_id": str(getattr(p, "id", "")),
                           "club": club,
                           "club_name": _club(league, code, club)["full"]
                           if club in _CLUB_INDEX[code] else "",
                           "detail": detail, "tracked": True,
                           "nhl_team": getattr(team, "team_name", "")})
            _award_honour(league, state, on_date, p, team, season, code,
                          kind, f"{_label(league, code)} {label}", app=app)
        else:
            club = table[min(fallback_club_idx, len(table) - 1)]
            awards.append({"kind": kind, "label": label,
                           "player": _generated_star(state, code, season,
                                                     club, kind),
                           "player_id": "", "club": club,
                           "club_name": _club(league, code, club)["full"],
                           "detail": "", "tracked": False, "nhl_team": ""})

    def standing_out(rows):
        """The same rows scored by how far each is above his own kind."""
        if len(rows) < 3:
            return []
        scores = [r[0] for r in rows]
        mean = sum(scores) / len(scores)
        spread = (sum((v - mean) ** 2 for v in scores) / len(scores)) ** 0.5
        return [((r[0] - mean) / max(spread, 1e-6), *r[1:]) for r in rows]

    add("mvp", "Most Valuable Player",
        standing_out(skaters) + standing_out(goalies) or skaters, 0)
    add("scoring", "Scoring Champion", skaters, 0)
    add("goalie", "Top Goaltender", goalies, 1)
    add("prospect", "Top Prospect", prospects, 2)
    ls["awards"] = awards
    state["metrics"]["awards"] = int(state["metrics"].get("awards", 0)) \
        + len(awards)
    mvp = awards[0]
    _news(state, app, on_date,
          f"🏆 {_label(league, code)} MVP: {mvp['player']} ({mvp['club_name']})"
          + (f" -- {mvp['detail']}." if mvp["detail"] else "."))
    for a in awards:
        state["history"].append(
            {"season": int(season), "league": code, "kind": a["kind"],
             "label": a["label"], "player": a["player"], "club": a["club"],
             "club_name": a["club_name"], "date": on_date.isoformat()})
    del state["history"][:-_HISTORY_CAP]


# ---------------------------------------------------------------------------
# Playoffs
# ---------------------------------------------------------------------------

def _seed_bracket(ls, code: str, season: int) -> Dict[str, Any]:
    n = playoff_places(code)
    seeds = _sorted_clubs(ls, code)[:n]
    order = [0]                 # 1-8, 4-5, 2-7, 3-6 and the same for 16
    while len(order) < n // 2:
        order = [x for i in order for x in (i, len(order) * 2 - 1 - i)]
    pairs = [(seeds[i], seeds[n - 1 - i]) for i in order]
    rounds = [[{"home": h, "away": a, "hw": 0, "aw": 0, "games": [],
                "winner": None, "round": 0, "slot": i}
               for i, (h, a) in enumerate(pairs)]]
    return {"seeds": seeds, "rounds": rounds, "champion": None,
            "runner_up": None, "started": _playoff_start(code, season)
            .isoformat()}


def _round_name(code: str, rnd: int, total_rounds: int = 3) -> str:
    names = ("Regional semifinal", "Regional final",
             "Frozen Four semifinal", "National Championship") \
        if code == "NCAA" else \
        ("First round", "Quarterfinal", "Semifinal", "Final")
    return names[max(0, min(3, rnd + 4 - total_rounds))]


def _playoff_game_due(code: str, season: int, series, on_date: date) -> bool:
    if series.get("winner"):
        return False
    game_idx = len(series.get("games") or [])
    return on_date >= _series_game_date(code, season,
                                        int(series["round"]), game_idx)


def _advance_playoffs(league, state, bucket, code: str, season: int,
                      on_date: date, app, report):
    ls = bucket["leagues"][code]
    if not ls.get("reg_done"):
        return
    if ls.get("playoffs") is None:
        if on_date < _playoff_start(code, season) - timedelta(days=2):
            return
        ls["playoffs"] = _seed_bracket(ls, code, season)
        seeds = ls["playoffs"]["seeds"]
        _news(state, app, on_date,
              f"🏒 {_label(league, code)} playoffs are set: "
              + ", ".join(_club(league, code, s)["full"] for s in seeds[:4])
              + " lead the bracket.")
        # Human inbox: your prospect made it / missed it (one line).
        for team, p, st in _tracked_in_league(league, code):
            if _human(team) and st.get("club") in seeds:
                _inbox(state, team, on_date,
                       f"{_label(league, code)} playoffs: {_name(p)}",
                       f"{_name(p)}'s {_club(league, code, st['club'])['full']} "
                       f"made the {_label(league, code)} playoffs as the "
                       f"#{seeds.index(st['club']) + 1} seed. Playoff "
                       f"games are development gold -- he will keep "
                       f"logging games while his club survives.",
                       player=p)
    po = ls["playoffs"]
    if po.get("champion"):
        return
    wins_needed = LEAGUES[code]["series_wins"]
    # Play every due game in the current (latest) round. Rounds are
    # created only when the previous round is complete, and their
    # game dates are pre-spaced, so catch-up replays identically.
    while True:
        rnd = len(po["rounds"]) - 1
        series_list = po["rounds"][rnd]
        played_any = False
        for series in series_list:
            while _playoff_game_due(code, season, series, on_date):
                game_idx = len(series["games"])
                # Home ice: higher seed hosts 1,2,5,7 (2-2-1-1-1);
                # single elimination is neutral-site, seed = "home".
                home_is_seed = game_idx in (0, 1, 4, 6) or wins_needed == 1
                home = series["home"] if home_is_seed else series["away"]
                away = series["away"] if home_is_seed else series["home"]
                gid = (f"{code}-{season}-PO{rnd}S{series['slot']}"
                       f"G{game_idx}")
                fixture = {"id": gid,
                           "date": _series_game_date(
                               code, season, rnd, game_idx).isoformat(),
                           "home": home, "away": away, "playoff": True}
                result = _simulate_game(state, code, gid, home, away,
                                        ls, playoff=True)
                _record_result(ls, fixture, result,
                               {"round": rnd, "slot": series["slot"]})
                series["games"].append(
                    {"date": fixture["date"], "home": home, "away": away,
                     "hg": result["home_goals"], "ag": result["away_goals"],
                     "ot": bool(result["ot"])})
                winner = home if result["home_goals"] > result["away_goals"] \
                    else away
                if winner == series["home"]:
                    series["hw"] += 1
                else:
                    series["aw"] += 1
                state["metrics"]["playoff_games"] = int(
                    state["metrics"].get("playoff_games", 0)) + 1
                report["playoff_games"] += 1
                played_any = True
                if series["hw"] >= wins_needed or series["aw"] >= wins_needed:
                    series["winner"] = series["home"] \
                        if series["hw"] >= wins_needed else series["away"]
                    break
        if not all(s.get("winner") for s in series_list):
            return
        winners = [s["winner"] for s in series_list]
        if len(winners) == 1:
            _crown_champion(league, state, bucket, code, season,
                            on_date, app, report)
            return
        # Next round: re-seed by original seed (best remaining hosts).
        seed_rank = {cid: i for i, cid in enumerate(po["seeds"])}
        winners.sort(key=lambda c: seed_rank.get(c, 99))
        pairs = [(winners[i], winners[len(winners) - 1 - i])
                 for i in range(len(winners) // 2)]
        po["rounds"].append(
            [{"home": h, "away": a, "hw": 0, "aw": 0, "games": [],
              "winner": None, "round": rnd + 1, "slot": i}
             for i, (h, a) in enumerate(pairs)])
        if not played_any:
            return


def _crown_champion(league, state, bucket, code: str, season: int,
                    on_date: date, app, report):
    ls = bucket["leagues"][code]
    po = ls["playoffs"]
    final = po["rounds"][-1][0]
    champ = final["winner"]
    runner = final["away"] if champ == final["home"] else final["home"]
    po["champion"], po["runner_up"] = champ, runner
    ls["champion"], ls["runner_up"] = champ, runner
    trophy = _trophy(league, code)
    champ_name = _club(league, code, champ)["full"]
    state["metrics"]["champions"] = \
        int(state["metrics"].get("champions", 0)) + 1
    report["champions"].append({"league": code, "club": champ,
                                "club_name": champ_name,
                                "runner_up": runner})
    _news(state, app, on_date,
          f"🏆 {champ_name} win the {_label(league, code)} {trophy}, beating "
          f"{_club(league, code, runner)['full']} in the final.")
    state["history"].append(
        {"season": int(season), "league": code, "kind": "champion",
         "label": trophy, "club": champ, "club_name": champ_name,
         "runner_up": runner, "date": on_date.isoformat()})
    del state["history"][:-_HISTORY_CAP]
    # Playoff MVP: best tracked production on the champion, else star.
    best = None
    for team, p, st in _tracked_in_league(league, code):
        if st.get("club") != champ:
            continue
        live = st.get("live") or {}
        gp = int(live.get("gp", 0) or 0)
        if gp < 8:
            continue
        score = (int(live.get("pts", 0) or 0) / gp) if not _is_goalie(p) \
            else 0.0
        if best is None or score > best[0]:
            best = (score, team, p, st)
        _award_honour(league, state, on_date, p, team, season, code,
                      "champion", f"{_label(league, code)} champion ({trophy})", app=app)
    if best is not None and best[0] > 0:
        _t, _p = best[1], best[2]
        ls.setdefault("awards", []).append(
            {"kind": "playoff_mvp", "label": "Playoff MVP",
             "player": _name(_p), "player_id": str(getattr(_p, "id", "")),
             "club": champ, "club_name": champ_name, "detail": "",
             "tracked": True, "nhl_team": getattr(_t, "team_name", "")})
        _award_honour(league, state, on_date, _p, _t, season, code,
                      "playoff_mvp", f"{_label(league, code)} Playoff MVP", app=app)
        _news(state, app, on_date,
              f"⭐ {_name(_p)} is the {_label(league, code)} Playoff MVP for {champ_name}.")


# ---------------------------------------------------------------------------
# Memorial Cup (CHL champions + host)
# ---------------------------------------------------------------------------

def _advance_memorial(league, state, bucket, season: int,
                      on_date: date, app, report):
    champs = {}
    for code in _CHL:
        champ = bucket["leagues"][code].get("champion")
        if not champ:
            return
        champs[code] = champ
    mem = bucket.get("memorial")
    if not isinstance(mem, dict):
        # Host rotates by season; host club = best regular-season
        # points club in the host league that did not win it.
        host_code = _CHL[season % len(_CHL)]
        host_ls = bucket["leagues"][host_code]
        host_club = next(
            (c for c in _sorted_clubs(host_ls, host_code)
             if c != champs[host_code]), champs[host_code])
        entrants = [{"league": c, "club": champs[c]} for c in _CHL]
        entrants.append({"league": host_code, "club": host_club,
                         "host": True})
        rr = []
        pairings = [(0, 1), (2, 3), (0, 2), (1, 3), (0, 3), (1, 2)]
        for i, (a, b) in enumerate(pairings):
            rr.append({"id": f"MEM-{season}-RR{i}",
                       "date": date(season + 1, 5, 18 + i).isoformat(),
                       "home_idx": a, "away_idx": b, "result": None})
        mem = {"entrants": entrants, "round_robin": rr, "final": None,
               "champion": None, "host_league": host_code}
        bucket["memorial"] = mem
        _news(state, app, on_date,
              "🏆 Memorial Cup field is set: " + ", ".join(
                  _club(league, e["league"], e["club"])["full"]
                  + (" (host)" if e.get("host") else "")
                  for e in entrants) + ".")
    if mem.get("champion"):
        return

    def play(fixture, home_e, away_e, gid):
        # Cross-league: price both clubs in their own league state,
        # simulate on OHL scoring with each club's own strength.
        ls_home = bucket["leagues"][home_e["league"]]
        ls_away = bucket["leagues"][away_e["league"]]
        proxy = {"strengths": {
            home_e["club"]: ls_home["strengths"].get(home_e["club"], 64),
            away_e["club"]: ls_away["strengths"].get(away_e["club"], 64)}}
        result = _simulate_game(state, "OHL", gid, home_e["club"],
                                away_e["club"], proxy, playoff=True)
        fixture["result"] = {"hg": result["home_goals"],
                             "ag": result["away_goals"],
                             "ot": bool(result["ot"])}
        state["metrics"]["playoff_games"] = int(
            state["metrics"].get("playoff_games", 0)) + 1
        report["playoff_games"] += 1
        return result

    for fixture in mem["round_robin"]:
        if fixture["result"] is None and \
                on_date >= date.fromisoformat(fixture["date"]):
            play(fixture, mem["entrants"][fixture["home_idx"]],
                 mem["entrants"][fixture["away_idx"]], fixture["id"])
    if any(f["result"] is None for f in mem["round_robin"]):
        return
    if mem.get("final") is None:
        table = [{"idx": i, "pts": 0, "gd": 0}
                 for i in range(len(mem["entrants"]))]
        for f in mem["round_robin"]:
            r = f["result"]
            for idx, gf, ga in ((f["home_idx"], r["hg"], r["ag"]),
                                (f["away_idx"], r["ag"], r["hg"])):
                table[idx]["gd"] += gf - ga
                if gf > ga:
                    table[idx]["pts"] += 2
                elif r["ot"]:
                    table[idx]["pts"] += 1
        table.sort(key=lambda t: (-t["pts"], -t["gd"], t["idx"]))
        mem["final"] = {"id": f"MEM-{season}-F",
                        "date": date(season + 1, 5, 25).isoformat(),
                        "home_idx": table[0]["idx"],
                        "away_idx": table[1]["idx"], "result": None}
        mem["table"] = table
    final = mem["final"]
    if final["result"] is None and \
            on_date >= date.fromisoformat(final["date"]):
        play(final, mem["entrants"][final["home_idx"]],
             mem["entrants"][final["away_idx"]], final["id"])
        r = final["result"]
        win_idx = final["home_idx"] if r["hg"] > r["ag"] \
            else final["away_idx"]
        lose_idx = final["away_idx"] if win_idx == final["home_idx"] \
            else final["home_idx"]
        win_e, lose_e = mem["entrants"][win_idx], mem["entrants"][lose_idx]
        mem["champion"] = dict(win_e)
        mem["runner_up"] = dict(lose_e)
        champ_name = _club(league, win_e["league"], win_e["club"])["full"]
        state["metrics"]["champions"] = \
            int(state["metrics"].get("champions", 0)) + 1
        report["champions"].append({"league": "Memorial Cup",
                                    "club": win_e["club"],
                                    "club_name": champ_name,
                                    "runner_up": lose_e["club"]})
        _news(state, app, on_date,
              f"🏆 {champ_name} win the Memorial Cup, beating "
              f"{_club(league, lose_e['league'], lose_e['club'])['full']} "
              f"in the final.")
        state["history"].append(
            {"season": int(season), "league": "Memorial Cup",
             "kind": "champion", "label": "Memorial Cup",
             "club": win_e["club"], "club_name": champ_name,
             "runner_up": lose_e["club"], "date": final["date"]})
        del state["history"][:-_HISTORY_CAP]
        for team, p, st in _tracked_in_league(league, win_e["league"]):
            if st.get("club") == win_e["club"]:
                _award_honour(league, state, on_date, p, team, season,
                              "Memorial Cup", "champion",
                              "Memorial Cup champion", app=app)


# ---------------------------------------------------------------------------
# Advance (host-authority, idempotent, catch-up == day-by-day)
# ---------------------------------------------------------------------------

def _advance_one_date(league, state, bucket, season: int,
                      on_date: date, app, report):
    epoch = on_date.toordinal() // 7
    # Detail levels (lane E v102): only ENHANCED leagues sim fixtures/
    # playoffs/awards game-by-game. View-only leagues maintain a
    # strength snapshot (weekly epoch, for the on-read table) and
    # club context; background leagues maintain neither. Player
    # stats/development for view-only/background accrue weekly in
    # pipeline_live/prospect_world -- never daily here.
    detail = {c: detail_for(league, c, app) for c in LEAGUES}
    report.setdefault("detail", detail)
    live_codes = [c for c in LEAGUES if detail[c] != "background"]
    # Weekly epoch: strength snapshot + context/morale refresh. Fixed
    # epoch boundaries (not "7 days since last tick") are what make a
    # catch-up jump land on the same tables as day-by-day play.
    if live_codes and any(
            bucket["leagues"][c].get("strength_epoch") != epoch
            for c in live_codes):
        _refresh_strengths(league, bucket, season, epoch,
                           codes=live_codes)
        _refresh_contexts(league, bucket, season, on_date,
                          codes=live_codes)
    for code in LEAGUES:
        if detail[code] != "enhanced":
            continue
        ls = bucket["leagues"][code]
        start, end = _window_dates(code, season)
        if start <= on_date <= end and not ls.get("reg_done"):
            for fixture in _fixtures_on(code, season,
                                        state["base_seed"], on_date,
                                        _season_ids(ls, code)):
                result = _simulate_game(state, code, fixture["id"],
                                        fixture["home"], fixture["away"],
                                        ls)
                _apply_result(ls, code, fixture, result)
                _record_result(ls, fixture, result)
                ls["played"] = int(ls.get("played", 0)) + 1
                state["metrics"]["games"] = \
                    int(state["metrics"].get("games", 0)) + 1
                report["games"] += 1
        if on_date > end and not ls.get("reg_done"):
            # Safety net: any fixture dated <= end that a restored /
            # jumped save skipped is played now, in schedule order,
            # so the table is always complete before awards/seeding.
            total = len(schedule(code, season, state["base_seed"],
                                   _season_ids(ls, code)))
            if int(ls.get("played", 0)) < total:
                # Results list is capped; the played counter is the
                # authority. A shortfall means dates were skipped
                # (capped catch-up / restored save): rebuild the
                # table deterministically (see _rebuild_table).
                _rebuild_table(state, ls, code, season)
            ls["reg_done"] = True
            _decide_awards(league, state, bucket, code, season,
                           on_date, app)
            report["reg_seasons_done"].append(code)
        _advance_playoffs(league, state, bucket, code, season,
                          on_date, app, report)
    # Memorial Cup needs real CHL champions: enhanced CHL only. A
    # view-only CHL still crowns league champions (snapshot), but no
    # Memorial Cup bracket is fabricated from snapshots.
    if all(detail[c] == "enhanced" for c in _CHL):
        _advance_memorial(league, state, bucket, season, on_date, app,
                          report)


def _rebuild_table(state, ls, code: str, season: int):
    """Recompute a table from scratch (deterministic results).

    Used only when a save/jump skipped regular-season dates: results
    are a pure function of the strength snapshot, but the snapshot
    moved weekly, so a rebuild prices the whole season at the final
    snapshot. That is an approximation for skipped time only -- the
    normal day-by-day/catch-up path never rebuilds.
    """
    ls["standings"] = {c: _fresh_record() for c in ls["standings"]}
    ls["results"] = []
    ls["played"] = 0
    for fixture in schedule(code, season, state["base_seed"],
                                   _season_ids(ls, code)):
        result = _simulate_game(state, code, fixture["id"],
                                fixture["home"], fixture["away"], ls)
        _apply_result(ls, code, fixture, result)
        _record_result(ls, fixture, result)
        ls["played"] += 1


def advance_day(league, current_date: date, app=None,
                host_authority: bool = True) -> Dict[str, Any]:
    """Advance all pipeline leagues to ``current_date``. Never raises.

    Processes every unprocessed date in order (bounded), so calling
    it daily (pipeline_live) and calling it after a jump produce the
    same tables. MP clients are a no-op (host owns the world).
    """
    report: Dict[str, Any] = {"date": str(current_date), "skipped": None,
                              "days_processed": 0, "games": 0,
                              "playoff_games": 0, "champions": [],
                              "reg_seasons_done": []}
    try:
        if league is None or current_date is None:
            report["skipped"] = "no_league"
            return report
        if isinstance(current_date, str):
            current_date = date.fromisoformat(current_date[:10])
        if hasattr(current_date, "date") and not isinstance(
                current_date, date):
            current_date = current_date.date()
        if not host_authority or (
                app is not None
                and getattr(app, "mp_client", None) is not None
                and getattr(app, "mp_host", None) is None):
            report["skipped"] = "mp_client"
            return report
        state = ensure_state(league)
        last = state.get("last_advance")
        last_date = None
        if last:
            try:
                last_date = date.fromisoformat(str(last))
            except Exception:
                last_date = None
        if last_date is not None and current_date <= last_date:
            report["skipped"] = "already_advanced"
            return report
        if last_date is None:
            # First ever advance: start from the season's earliest
            # window so a mid-season start still builds real tables
            # up to today (bounded by the catch-up cap).
            season = _season_of(current_date)
            first = min(_window_dates(c, season)[0] for c in LEAGUES)
            if (current_date - first).days > _CATCHUP_CAP_DAYS:
                first = current_date
            days = [first + timedelta(days=i)
                    for i in range((current_date - first).days + 1)]
        else:
            span = (current_date - last_date).days
            if span > _CATCHUP_CAP_DAYS:
                days = [current_date]
                report["catchup_capped"] = span
            else:
                days = [last_date + timedelta(days=i)
                        for i in range(1, span + 1)]
        assign_clubs(league)
        for d in days:
            # Done once begun: an error half-way through a day must not
            # have its games played a second time.
            state["last_advance"] = d.isoformat()
            season = _season_of(d)
            bucket = ensure_season(league, season)
            _advance_one_date(league, state, bucket, season, d, app,
                              report)
            report["days_processed"] += 1
        report["metrics"] = dict(state.get("metrics") or {})
        return report
    except Exception as exc:  # tables must never break the day
        logging.getLogger(__name__).exception("junior and minor leagues")
        report["error"] = str(exc)
        return report


# Back-compat / explicit name for standalone callers.
advance_to = advance_day


# ---------------------------------------------------------------------------
# Player game context (what pipeline_live consumes)
# ---------------------------------------------------------------------------

def player_game_context(league, player, st: Dict[str, Any],
                        on_date: date, app=None) -> Optional[Dict[str, Any]]:
    """The player's club game today, or None if his club is idle.

    Returns opponent, home/away, the already-simulated result (club
    games advance before player stat lines in pipeline_live's tick),
    playoff flag, and a bounded production multiplier from the
    club-vs-opponent strength gap. Memorial Cup games count too.
    """
    try:
        code = st.get("league")
        if code not in LEAGUES:
            return None
        # View-only/background leagues sim no fixtures: no club game
        # context exists. Callers fall back to the weekly aggregate.
        if detail_for(league, code, app) != "enhanced":
            return None
        club = assign_club(league, player, st)
        if not club:
            return None
        state, bucket, ls = _league_state(league, code,
                                          _season_of(on_date))
        iso = on_date.isoformat()
        for row in reversed(ls.get("results") or []):
            if row.get("date") != iso:
                continue
            if club not in (row.get("home"), row.get("away")):
                continue
            home = row["home"] == club
            opp = row["away"] if home else row["home"]
            gf = row["hg"] if home else row["ag"]
            ga = row["ag"] if home else row["hg"]
            par = float(LEAGUES[code]["par"])
            own_s = float((ls.get("strengths") or {}).get(club, par))
            opp_s = float((ls.get("strengths") or {}).get(opp, par))
            return {"league": code, "club": club,
                    "club_name": _club(league, code, club)["full"],
                    "opponent": opp,
                    "opponent_name": _club(league, code, opp)["full"],
                    "home": home, "won": gf > ga, "ot": bool(row.get("ot")),
                    "gf": gf, "ga": ga, "margin": gf - ga,
                    "playoff": bool(row.get("playoff")),
                    "prod_mult": round(max(0.88, min(
                        1.12, 1.0 + (own_s - opp_s) * 0.012)), 3),
                    "context_factor": st.get("context_factor", 1.0)}
        # Memorial Cup fixture for CHL players.
        mem = bucket.get("memorial")
        if isinstance(mem, dict) and code in _CHL:
            fixtures = list(mem.get("round_robin") or [])
            if mem.get("final"):
                fixtures.append(mem["final"])
            for f in fixtures:
                if f.get("date") != iso or not f.get("result"):
                    continue
                entrants = mem["entrants"]
                for side, idx_key, other_key in (
                        ("home", "home_idx", "away_idx"),
                        ("away", "away_idx", "home_idx")):
                    e = entrants[f[idx_key]]
                    if e["league"] == code and e["club"] == club:
                        opp_e = entrants[f[other_key]]
                        r = f["result"]
                        gf = r["hg"] if side == "home" else r["ag"]
                        ga = r["ag"] if side == "home" else r["hg"]
                        return {"league": "Memorial Cup", "club": club,
                                "club_name":
                                    _club(league, code, club)["full"],
                                "opponent": opp_e["club"],
                                "opponent_name": _club(
                                    league, opp_e["league"],
                                    opp_e["club"])["full"],
                                "home": side == "home", "won": gf > ga,
                                "ot": bool(r.get("ot")), "gf": gf,
                                "ga": ga, "margin": gf - ga,
                                "playoff": True, "prod_mult": 1.0,
                                "context_factor":
                                    st.get("context_factor", 1.0)}
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Tables / UI data
# ---------------------------------------------------------------------------

def _view_only_rows(league, code: str, season: int,
                    as_of: Optional[date] = None) -> List[Dict[str, Any]]:
    """Deterministic strength-based table snapshot (view-only detail).

    No fixtures were simmed: games played follows the league window,
    each club's record is its seeded strength priced over those games
    with a seeded weekly-epoch jitter, so the table moves week to
    week, is identical on re-read, and lands on a plausible final
    table + champion. This is the EHM View Only contract: browsable
    standings without paying for game-by-game simulation.
    """
    state, _bucket, ls = _league_state(league, code, season)
    spec = LEAGUES[code]
    if as_of is None:
        as_of = _last_day(league, state)
    start, end = _window_dates(code, season)
    total_games = int(spec["games"])
    if as_of < start:
        gp = 0
    elif as_of >= end:
        gp = total_games
    else:
        frac = (as_of - start).days / max(1, (end - start).days)
        gp = int(round(total_games * frac))
    # The table stops moving when the season does: the champion below is
    # drawn from it.
    epoch = min(as_of, end).toordinal() // 7
    par = float(spec["par"])
    three_pt = spec["points"] == "3pt"
    clubs = _season_clubs(ls, code)
    strengths = {
        club["id"]: float((ls.get("strengths") or {}).get(
            club["id"],
            _base_strength(state, code, season, club["id"])))
        for club in clubs}
    # Clubs play each other, so each is measured against this league's
    # own average: wins and losses, goals for and against, then balance.
    average = sum(strengths.values()) / max(1, len(strengths))
    rows = []
    for club in clubs:
        cid = club["id"]
        club = _club(league, code, cid)
        strength = strengths[cid]
        rng = random.Random(
            f"pipeline-viewonly-{state['base_seed']}-{season}-{code}-"
            f"{cid}-{epoch}")
        # Win share from strength edge; OT share ~22% of games.
        win_share = max(0.18, min(0.82,
                                  0.5 + (strength - average) * 0.045
                                  + rng.gauss(0, 0.03)))
        wins = int(round(gp * win_share))
        ot_games = int(round(gp * 0.22))
        otw = int(round(ot_games * win_share))
        otl = max(0, ot_games - otw)
        rw = max(0, wins - otw)
        losses = max(0, gp - wins - otl)
        if three_pt:
            pts = rw * 3 + otw * 2 + otl
        else:
            pts = wins * 2 + otl
        gf = int(round(gp * float(spec["goals"])
                       * (1.0 + (strength - average) * 0.03)
                       + rng.gauss(0, max(1.0, gp * 0.08))))
        ga = int(round(gp * float(spec["goals"])
                       * (1.0 - (strength - average) * 0.03)
                       + rng.gauss(0, max(1.0, gp * 0.08))))
        rows.append({
            "club": cid, "city": club["city"], "name": club["name"],
            "full": club["full"], "gp": gp, "w": rw, "otw": otw,
            "l": losses, "otl": otl, "rw": rw, "pts": pts,
            "gf": max(0, gf), "ga": max(0, ga),
            "gd": max(0, gf) - max(0, ga),
            "home": "", "away": "", "last10": "",
            "form_pct": round(pts / max(1, (3 if three_pt else 2) * gp), 3)
            if gp else 0.5,
            "streak": "", "strength": strength,
            "detail": "view_only",
        })
    rows.sort(key=lambda r: (-r["pts"], -r["rw"], -r["gd"], -r["gf"],
                             r["club"]))
    # Champion once the regular season is complete: seeded pick among
    # the top 8 weighted by strength (playoffs happened, off-screen).
    champion = None
    if gp >= total_games and rows:
        rng = random.Random(
            f"pipeline-viewonly-champ-{state['base_seed']}-{season}-{code}")
        top = rows[:8]
        weights = [max(0.2, 1.0 + (r["strength"] - par) * 0.25)
                   * (1.25 - 0.05 * i) for i, r in enumerate(top)]
        champion = rng.choices(top, weights=weights, k=1)[0]["club"]
    for rank, r in enumerate(rows, start=1):
        r["rank"] = rank
        r["playoff_cut"] = rank <= playoff_places(code)
        r["champion"] = champion is not None and r["club"] == champion
    return rows


def standings_table(league, code: str,
                    season: Optional[int] = None,
                    app=None) -> List[Dict[str, Any]]:
    """Sorted table rows for one league (UI-ready plain dicts).

    Detail-aware: enhanced = simmed table, view_only = strength
    snapshot, background = [] (no table maintained, by design).
    """
    if code not in LEAGUES:
        return []
    detail = detail_for(league, code, app)
    if detail == "background":
        return []
    if detail == "view_only":
        state = ensure_state(league)
        if season is None:
            season = state.get("season") or _season_of(date.today())
        return _view_only_rows(league, code, int(season))
    _state, _bucket, ls = _league_state(league, code, season)
    rows = []
    for rank, cid in enumerate(_sorted_clubs(ls, code), start=1):
        r = ls["standings"].get(cid) or _fresh_record()
        club = _club(league, code, cid)
        rows.append({
            "rank": rank, "club": cid, "city": club["city"],
            "name": club["name"], "full": club["full"],
            "gp": int(r["gp"]), "w": int(r["w"]), "otw": int(r["otw"]),
            "l": int(r["l"]), "otl": int(r["otl"]), "rw": int(r["rw"]),
            "pts": int(r["pts"]), "gf": int(r["gf"]), "ga": int(r["ga"]),
            "gd": int(r["gf"]) - int(r["ga"]),
            "home": f"{r.get('hw', 0)}-{r.get('hl', 0)}",
            "away": f"{r.get('aw', 0)}-{r.get('al', 0)}",
            "last10": "".join({"W": "W", "OTW": "w", "OTL": "o",
                               "L": "L"}.get(x, "-")
                              for x in (r.get("last10") or [])),
            "form_pct": round(_form_pct(r, code), 3),
            "streak": r.get("streak", ""),
            "strength": float((ls.get("strengths") or {}).get(
                cid, LEAGUES[code]["par"])),
            "playoff_cut": rank <= playoff_places(code),
            "champion": ls.get("champion") == cid,
        })
    return rows


def _result_row(league, code: str, row: Dict[str, Any]) -> Dict[str, Any]:
    return {"date": row["date"], "league": code,
            "home": row["home"], "away": row["away"],
            "home_name": _club(league, code, row["home"])["full"],
            "away_name": _club(league, code, row["away"])["full"],
            "hg": row["hg"], "ag": row["ag"], "ot": bool(row.get("ot")),
            "so": bool(row.get("so")), "playoff": bool(row.get("playoff")),
            "score": f"{row['hg']}-{row['ag']}"
                     + (" SO" if row.get("so") else " OT" if row.get("ot")
                        else "")}


def recent_results(league, code: str, n: int = 15,
                   season: Optional[int] = None) -> List[Dict[str, Any]]:
    if code not in LEAGUES:
        return []
    _s, _b, ls = _league_state(league, code, season)
    return [_result_row(league, code, r)
            for r in list(ls.get("results") or [])[-int(n):]][::-1]


def upcoming_fixtures(league, code: str, on_date: Optional[date] = None,
                      n: int = 15,
                      season: Optional[int] = None) -> List[Dict[str, Any]]:
    if code not in LEAGUES:
        return []
    state, _b, ls = _league_state(league, code, season)
    if on_date is None:
        on_date = _last_day(league, state)
    season = int(season or state.get("season") or _season_of(on_date))
    played = {r["id"] for r in ls.get("results") or []}
    out = []
    for f in schedule(code, season, state["base_seed"],
                                   _season_ids(ls, code)):
        if f["date"] < on_date.isoformat() or f["id"] in played:
            continue
        out.append({"date": f["date"], "league": code,
                    "home": f["home"], "away": f["away"],
                    "home_name": _club(league, code, f["home"])["full"],
                    "away_name": _club(league, code, f["away"])["full"],
                    "playoff": False})
        if len(out) >= int(n):
            break
    return out


def playoff_bracket(league, code: str,
                    season: Optional[int] = None) -> Dict[str, Any]:
    if code not in LEAGUES:
        return {}
    _s, _b, ls = _league_state(league, code, season)
    po = ls.get("playoffs")
    if not isinstance(po, dict):
        return {"league": code, "started": False, "seeds": [],
                "rounds": [], "champion": None,
                "trophy": _trophy(league, code)}
    rounds = []
    for rnd, series_list in enumerate(po.get("rounds") or []):
        rounds.append({
            "round": rnd, "name": _round_name(
                code, rnd, max(1, len(po.get("seeds") or ())).bit_length() - 1),
            "series": [{
                "home": s["home"], "away": s["away"],
                "home_name": _club(league, code, s["home"])["full"],
                "away_name": _club(league, code, s["away"])["full"],
                "hw": int(s["hw"]), "aw": int(s["aw"]),
                "winner": s.get("winner"),
                "games": [dict(g) for g in s.get("games") or []],
                "summary": (f"{_club(league, code, s['home'])['full']} "
                            f"{s['hw']}-{s['aw']} "
                            f"{_club(league, code, s['away'])['full']}"),
            } for s in series_list]})
    champ = po.get("champion")
    return {"league": code, "started": True,
            "seeds": [{"seed": i + 1, "club": cid,
                       "full": _club(league, code, cid)["full"]}
                      for i, cid in enumerate(po.get("seeds") or [])],
            "rounds": rounds, "champion": champ,
            "champion_name": _club(league, code, champ)["full"]
            if champ else None,
            "runner_up": po.get("runner_up"),
            "trophy": _trophy(league, code)}


def champions_history(league, n: int = 30) -> List[Dict[str, Any]]:
    state = ensure_state(league)
    return [dict(h) for h in list(state.get("history") or [])[-int(n):]][::-1]


def tracked_prospects(league, code: Optional[str] = None,
                      team=None) -> List[Dict[str, Any]]:
    """Tracked prospects with club/table context, best production first."""
    rows = []
    for t, p, st in _tracked_players(league):
        if code is not None and st.get("league") != code:
            continue
        if team is not None and t is not team:
            continue
        club = assign_club(league, p, st)
        live = st.get("live") or {}
        gp = int(live.get("gp", 0) or 0)
        rows.append({
            "player": _name(p), "player_id": str(getattr(p, "id", "")),
            "nhl_team": getattr(t, "team_name", ""),
            "league": st.get("league"), "route": st.get("route"),
            "club": club, "club_name": st.get("club_name", ""),
            "club_record": st.get("club_record", ""),
            "club_form": st.get("club_form"),
            "context_factor": st.get("context_factor", 1.0),
            "role": st.get("role"), "age": int(getattr(p, "age", 0) or 0),
            "overall": round(_overall(p), 1),
            "gp": gp, "g": int(live.get("g", 0) or 0),
            "a": int(live.get("a", 0) or 0),
            "pts": int(live.get("pts", 0) or 0),
            "ppg": round(int(live.get("pts", 0) or 0) / gp, 2) if gp else 0.0,
            "playoff_gp": int(live.get("playoff_gp", 0) or 0),
            "honours": list(st.get("honours") or []),
        })
    rows.sort(key=lambda r: (-r["ppg"], -r["pts"], r["player"]))
    return rows


def league_players(league, code: str) -> List[Dict[str, Any]]:
    """Every player the game follows in one league, best first: the
    player, his club, the NHL club holding his rights (or None) and his
    line this season. Stats only, so it gives no rating away."""
    rows = []
    for team, player, st in _tracked_players(league):
        if st.get("league") != code:
            continue
        rows.append({
            "player": player, "goalie": _is_goalie(player),
            "club": st.get("club_name") or "",
            "nhl_team": getattr(team, "team_name", "") or "",
            "line": dict(st.get("live") or {})})
    rows.sort(key=lambda r: (-int(r["line"].get("pts", 0) or 0),
                             -int(r["line"].get("w", 0) or 0),
                             -int(r["line"].get("gp", 0) or 0),
                             _name(r["player"])))
    return rows


def summary(league, app=None) -> Dict[str, Any]:
    """One-glance state for hubs: leaders, champions, metrics."""
    state = ensure_state(league)
    season = state.get("season")
    leaders, champions = {}, {}
    if season is not None:
        bucket = ensure_season(league, int(season))
        for code in LEAGUES:
            table = standings_table(league, code, int(season), app=app)
            if table and table[0]["gp"]:
                leaders[code] = {"club": table[0]["club"],
                                 "full": table[0]["full"],
                                 "pts": table[0]["pts"],
                                 "gp": table[0]["gp"]}
            champ = bucket["leagues"][code].get("champion")
            if not champ:
                champ = next((r["club"] for r in table
                              if r.get("champion")), None)
            if champ:
                champions[code] = _club(league, code, champ)["full"]
        mem = bucket.get("memorial")
        if isinstance(mem, dict) and mem.get("champion"):
            e = mem["champion"]
            champions["Memorial Cup"] = \
                _club(league, e["league"], e["club"])["full"]
    return {"season": season, "last_advance": state.get("last_advance"),
            "leaders": leaders, "champions": champions,
            "metrics": dict(state.get("metrics") or {}),
            "history": champions_history(league, 10)}


def tables_data(league, code: Optional[str] = None,
                app=None) -> Dict[str, Any]:
    """Everything a tables UI needs, per league, in plain dicts.

    Detail-aware: view-only leagues carry a snapshot table and
    tracked prospects but no results/fixtures/bracket/awards (none
    were simmed); background leagues carry prospects only.
    """
    codes = [code] if code in LEAGUES else list(LEAGUES)
    out: Dict[str, Any] = {"summary": summary(league, app=app),
                           "leagues": {}}
    for c in codes:
        _s, _b, ls = _league_state(league, c)
        detail = detail_for(league, c, app)
        enhanced = detail == "enhanced"
        table = standings_table(league, c, app=app)
        champion = ls.get("champion") if enhanced else next(
            (r["club"] for r in table if r.get("champion")), None)
        out["leagues"][c] = {
            "code": c, "label": _label(league, c),
            "name": league_name(league, c),
            "route": LEAGUES[c]["route"], "trophy": _trophy(league, c),
            "points_system": LEAGUES[c]["points"],
            "detail": detail,
            "standings": table,
            "recent": recent_results(league, c, 20) if enhanced else [],
            "upcoming": upcoming_fixtures(league, c, n=20)
            if enhanced else [],
            "bracket": playoff_bracket(league, c) if enhanced else None,
            "awards": [dict(a) for a in ls.get("awards") or []]
            if enhanced else [],
            "champion": champion,
            "prospects": tracked_prospects(league, c),
        }
    return out
