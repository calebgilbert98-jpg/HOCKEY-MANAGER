# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The smaller leagues of the world, and where every league belongs.

One table row per league: the fixtures and clubs ``pipeline_leagues``
runs it with, the development environment ``prospect_development`` reads,
and the country it is listed under. Clubs are stand-ins, as they are in
the larger leagues. Pure data; imports nothing from the game.

``par`` is the prospect scale of prospect_development (OHL 58, AHL 67);
the club-strength scale of pipeline_leagues sits PAR_OFFSET above it.
"""

PAR_OFFSET = 6


def _league(route, country, name, games, window, points, series_wins, goals,
            trophy, env, clubs):
    nhle, par, dev_junior, dev_pro = env
    rows = [tuple(part.strip() for part in row.split("/"))
            for row in clubs.split(",")]
    return {
        "route": route, "country": country, "name": name, "games": games,
        "window": window, "points": points, "series_wins": series_wins,
        "goals": goals, "trophy": trophy, "clubs": rows,
        "env": {"nhle": nhle, "par": par, "games": games,
                "dev_junior": dev_junior, "dev_pro": dev_pro}}


MORE_LEAGUES = {
    # -- junior -----------------------------------------------------------
    "DNL": _league(
        "juniors", "Germany", "DNL U20 (Germany)", 44, ((9, 10), (3, 5)),
        "3pt", 3, 3.40, "DNL Championship", (0.19, 50, 1.10, 0.70),
        "Berlin/Juniors, Mannheim/Juniors, Munich/Juniors, Cologne/Juniors,"
        "Dusseldorf/Juniors, Augsburg/Juniors, Ingolstadt/Juniors,"
        "Krefeld/Juniors, Landshut/Juniors, Kaufbeuren/Juniors,"
        "Rosenheim/Juniors, Iserlohn/Juniors"),
    "U20-Elit": _league(
        "juniors", "Switzerland", "U20-Elit (Switzerland)", 46,
        ((9, 10), (3, 5)), "3pt", 3, 3.35, "U20 Championship",
        (0.21, 51, 1.12, 0.70),
        "Zurich/Juniors, Bern/Juniors, Davos/Juniors, Lugano/Juniors,"
        "Zug/Juniors, Geneva/Juniors, Lausanne/Juniors, Fribourg/Juniors,"
        "Ambri/Juniors, Biel/Juniors, Langnau/Juniors, Kloten/Juniors"),
    "SVK-U20": _league(
        "juniors", "Slovakia", "Slovak U20 Extraliga", 48,
        ((9, 10), (3, 10)), "3pt", 3, 3.40, "U20 Championship",
        (0.19, 50, 1.10, 0.70),
        "Bratislava/Juniors, Kosice/Juniors, Banska Bystrica/Juniors,"
        "Zvolen/Juniors, Nitra/Juniors, Trencin/Juniors, Poprad/Juniors,"
        "Zilina/Juniors, Michalovce/Juniors, Nove Zamky/Juniors,"
        "Martin/Juniors, Liptovsky Mikulas/Juniors"),
    "NCDC": _league(
        "juniors", "USA", "National Collegiate Development Conference", 54,
        ((9, 10), (3, 20)), "2pt", 3, 3.20, "Dineen Cup",
        (0.20, 51, 1.10, 0.70),
        "Boston/Bays, Providence/Anchors, Rochester/Lakers,"
        "Long Island/Tides, Utica/Mills, Hartford/Cubs, Philadelphia/Arrows,"
        "New Haven/Harbors, Manchester/Spruce, Worcester/Sparks,"
        "Jersey Shore/Waves, Syracuse/Salt"),
    # -- second and third tiers of the big nations ------------------------
    "DEL2": _league(
        "europe", "Germany", "DEL2 (Germany 2)", 52, ((9, 15), (3, 5)),
        "3pt", 4, 3.15, "DEL2 Championship", (0.34, 57, 0.95, 1.00),
        "Dresden/Lions, Kassel/Huskies, Landshut/Castles, Ravensburg/Towers,"
        "Bad Nauheim/Devils, Kaufbeuren/Jokers, Rosenheim/Stars,"
        "Crimmitschau/Pirates, Weisswasser/Foxes, Freiburg/Wolves,"
        "Krefeld/Penguins, Regensburg/Rivers, Selb/Lynx,"
        "Heilbronn/Falcons"),
    "SL": _league(
        "europe", "Switzerland", "Swiss League (Switzerland 2)", 45,
        ((9, 15), (3, 1)), "3pt", 4, 3.15, "Swiss League Championship",
        (0.34, 57, 1.00, 0.95),
        "Basel/Basilisks, La Chaux-de-Fonds/Watchmen, Olten/Mice,"
        "Visp/Glaciers, Thurgau/Lions, Winterthur/Towers, Sierre/Suns,"
        "Chur/Capricorns, Arosa/Peaks, Martigny/Saints, Bellinzona/Keys,"
        "Kusnacht/Swans"),
    "CZE2": _league(
        "europe", "Czechia", "Czech First League (Czechia 2)", 52,
        ((9, 10), (3, 1)), "3pt", 4, 2.90, "First League Championship",
        (0.34, 57, 1.00, 0.95),
        "Jihlava/Hedgehogs, Prerov/Bison, Vsetin/Shepherds, Prostejov/Hawks,"
        "Chomutov/Pirates, Kolin/Goats, Pisek/Kings, Tabor/Crosses,"
        "Sokolov/Falcons, Prague/Stars, Frydek/Lynx, Porubka/Miners,"
        "Most/Lions, Benatky/Wolves"),
    "HockeyEttan": _league(
        "europe", "Sweden", "HockeyEttan (Sweden 3)", 42,
        ((9, 20), (3, 1)), "3pt", 2, 3.30, "Ettan Championship",
        (0.27, 53, 1.05, 0.85),
        "Boden/Bears, Pitea/Vikings, Ornskoldsvik/Foxes, Falun/Miners,"
        "Borlange/Steel, Huddinge/Hawks, Visby/Rams, Vastervik/Boats,"
        "Tranas/Pines, Kristianstad/Kings, Halmstad/Hammers,"
        "Helsingborg/Harbor, Skovde/Saints, Mariestad/Bulls,"
        "Lindesberg/Woods, Enkoping/Eagles"),
    # -- the rest of Europe -----------------------------------------------
    "NOR": _league(
        "europe", "Norway", "EliteHockey Ligaen (Norway)", 45,
        ((9, 12), (3, 1)), "3pt", 4, 3.10, "Norwegian Championship",
        (0.33, 57, 1.02, 0.95),
        "Oslo/Vikings, Stavanger/Oilmen, Sarpsborg/Sparks, Hamar/Storm,"
        "Trondheim/Blacks, Lillehammer/Lynx, Fredrikstad/Stars, Lorenskog/Elks,"
        "Narvik/Arctics, Bergen/Rain, Moss/Rovers, Baerum/Comets"),
    "DEN": _league(
        "europe", "Denmark", "Metal Ligaen (Denmark)", 48,
        ((9, 10), (3, 1)), "3pt", 4, 3.00, "Danish Championship",
        (0.33, 57, 1.02, 0.95),
        "Aalborg/Pirates, Esbjerg/Energy, Herning/Foxes, Odense/Bulldogs,"
        "Rungsted/Capitals, Sonderjylland/Eagles, Frederikshavn/Hawks,"
        "Herlev/Warriors, Rodovre/Bulls, Copenhagen/Crowns, Aarhus/Harbor,"
        "Hvidovre/Fighters"),
    "EIHL": _league(
        "europe", "Great Britain", "Elite Ice Hockey League (UK)", 54,
        ((9, 15), (4, 5)), "2pt", 2, 3.20, "League Championship",
        (0.31, 56, 0.90, 0.95),
        "Belfast/Giants, Cardiff/Devils, Sheffield/Steelers,"
        "Nottingham/Panthers, Coventry/Blaze, Glasgow/Clan, Guildford/Flames,"
        "Manchester/Storm, Dundee/Stars, Fife/Flyers, London/Lancers,"
        "Edinburgh/Capitals"),
    "Magnus": _league(
        "europe", "France", "Ligue Magnus (France)", 44,
        ((9, 10), (3, 1)), "3pt", 4, 3.20, "Magnus Cup",
        (0.30, 56, 0.95, 0.92),
        "Grenoble/Wolfhounds, Rouen/Dragons, Bordeaux/Boxers, Angers/Dukes,"
        "Amiens/Goths, Nice/Eagles, Cergy/Jokers, Chamonix/Pioneers,"
        "Marseille/Spartans, Briancon/Devils, Gap/Raptors, Anglet/Hormadi"),
    "AlpsHL": _league(
        "europe", "Italy", "Alps Hockey League", 44, ((9, 15), (3, 1)),
        "3pt", 3, 3.25, "Alps Championship", (0.27, 54, 1.00, 0.88),
        "Asiago/Stars, Cortina/Squirrels, Ritten/Buam, Merano/Eagles,"
        "Sterzing/Broncos, Gardena/Furies, Fassa/Falcons, Jesenice/Steel,"
        "Zell am See/Polar Bears, Lustenau/Lions, Bregenzerwald/Wood,"
        "Kitzbuhel/Eagles"),
    "Erste": _league(
        "europe", "Hungary", "Erste Liga (Hungary and Romania)", 44,
        ((9, 10), (3, 1)), "3pt", 4, 3.25, "Erste Liga Cup",
        (0.27, 54, 1.00, 0.88),
        "Budapest/Bulls, Ujpest/Lilacs, Ferencvaros/Eagles,"
        "Dunaujvaros/Steel, Debrecen/Phoenix, Miskolc/Bears,"
        "Miercurea Ciuc/Sport, Brasov/Wolves, Gheorgheni/Pines,"
        "Galati/Danubes, Bucharest/Stars, Szekesfehervar/Volans"),
    "PHL": _league(
        "europe", "Poland", "Polish Hockey League", 44, ((9, 10), (3, 1)),
        "3pt", 4, 3.20, "Polish Championship", (0.28, 54, 0.98, 0.88),
        "Katowice/Miners, Tychy/Brewers, Oswiecim/Castles, Krakow/Stripes,"
        "Jastrzebie/Coal, Torun/Energy, Sanok/Bears, Nowy Targ/Shamrocks,"
        "Bytom/Blasters, Sosnowiec/Blades, Gdansk/Harbor, Warsaw/Legion"),
    "LAT": _league(
        "europe", "Latvia", "Latvian Hockey League", 44, ((9, 15), (3, 10)),
        "3pt", 4, 3.50, "Latvian Championship", (0.24, 52, 1.05, 0.82),
        "Riga/Kings, Liepaja/Harbor, Jelgava/Elks, Ogre/Foxes,"
        "Ventspils/Amber, Daugavpils/Sparks, Valmiera/Stones, Rezekne/Lynx,"
        "Cesis/Towers, Tukums/Hawks, Kaunas/Knights, Tallinn/Vikings"),
    "BLR": _league(
        "europe", "Belarus", "Belarusian Extraleague", 50,
        ((9, 5), (3, 5)), "3pt", 4, 2.90, "Belarusian Championship",
        (0.31, 56, 1.00, 0.95),
        "Minsk/Youth, Grodno/Nemans, Soligorsk/Shakhtar, Zhlobin/Metal,"
        "Gomel/Lynx, Mogilev/Lions, Vitebsk/Rivers, Brest/Fortress,"
        "Novopolotsk/Chemists, Lida/Castles, Baranovichi/Aviators,"
        "Orsha/Lokos"),
    "KAZ": _league(
        "europe", "Kazakhstan", "Kazakhstan Hockey Championship", 52,
        ((9, 5), (3, 5)), "3pt", 4, 3.05, "Kazakhstan Championship",
        (0.29, 55, 1.00, 0.92),
        "Astana/Nomads, Karaganda/Saryarka, Almaty/Apples, Pavlodar/Irtysh,"
        "Oskemen/Torpedo, Petropavl/Kulager, Kokshetau/Arlan,"
        "Temirtau/Steel, Aktobe/Wolves, Atyrau/Beibars, Rudny/Miners,"
        "Semey/Humo"),
    "UKR": _league(
        "europe", "Ukraine", "Ukrainian Hockey League", 40,
        ((9, 20), (3, 1)), "3pt", 4, 3.30, "Ukrainian Championship",
        (0.25, 53, 1.00, 0.86),
        "Kyiv/Falcons, Kremenchuk/Bastion, Lviv/Lions, Kharkiv/Berserks,"
        "Odesa/Storm, Dnipro/Wolves, Kherson/Sea Lions, Sumy/Sharks,"
        "Brovary/Altair, Bila Tserkva/Leopards, Rivne/Bears,"
        "Uzhhorod/Carpathians"),
    "BeNe": _league(
        "europe", "Netherlands", "BeNe League", 40, ((9, 25), (3, 5)),
        "3pt", 3, 3.60, "BeNe Cup", (0.22, 51, 1.00, 0.80),
        "Tilburg/Trappers, Nijmegen/Devils, Heerenveen/Flyers,"
        "Den Haag/Storks, Geleen/Eaters, Eindhoven/Kempen, Groningen/Grizzlies,"
        "Liege/Bulldogs, Antwerp/Phantoms, Herentals/White Caps,"
        "Leuven/Chiefs, Mechelen/Golden Sharks"),
    # -- Asia -------------------------------------------------------------
    "ALIH": _league(
        "europe", "Japan", "Asia League", 40, ((9, 5), (3, 10)), "3pt", 3,
        3.10, "Asia League Cup", (0.29, 55, 0.98, 0.90),
        "Tomakomai/Eagles, Kushiro/Cranes, Nikko/Bucks, Yokohama/Grits,"
        "Hachinohe/Blades, Sapporo/Polaris, Anyang/Halla, Goyang/Elks,"
        "Seoul/Tigers, Beijing/Dragons, Harbin/Snow Tigers, Nagano/Alps"),
    # -- North American minors --------------------------------------------
    "SPHL": _league(
        "minor", "USA", "Southern Professional Hockey League", 56,
        ((10, 15), (4, 5)), "2pt", 2, 3.10, "President's Cup",
        (0.21, 50, 0.75, 0.82),
        "Peoria/Rivermen, Huntsville/Rockets, Birmingham/Bulls,"
        "Knoxville/Ice Bears, Pensacola/Ice Flyers, Roanoke/Rail Yard,"
        "Evansville/Thunderbolts, Fayetteville/Marksmen, Macon/Mayhem,"
        "Quad City/Storm, Biloxi/Gulls, Chattanooga/Trains"),
    "FPHL": _league(
        "minor", "USA", "Federal Prospects Hockey League", 56,
        ((10, 15), (4, 5)), "3pt", 2, 3.60, "Commissioner's Cup",
        (0.15, 46, 0.70, 0.72),
        "Binghamton/Black Bears, Danbury/Hatters, Watertown/Wolves,"
        "Port Huron/Prowlers, Columbus/River Dragons, Carolina/Thunderbirds,"
        "Motor City/Rockers, Baton Rouge/Zydeco, Mississippi/Sea Wolves,"
        "Monroe/Moccasins, Athens/Rock Lobsters, Danville/Dashers"),
}


# The clubs of the larger leagues as they stand in 2026-27. The normal
# game uses their real names (Chris, 2026-12-31); a fictional universe
# invents its own. "ID=City/Name" renames a club pipeline_leagues already
# has: the id stays, because saves hold it. Rows without an id are clubs
# it did not have; always add new ones at the end.
CLUBS_2026 = {
    "OHL": (
        "LDN=London/Knights, WSR=Windsor/Spitfires, OTT=Ottawa/67's,"
        "SSM=Soo/Greyhounds",
        "Brampton/Steelheads, Brantford/Bulldogs, Owen Sound/Attack,"
        "Sarnia/Sting"),
    "WHL": (
        "WPG=Wenatchee/Wild",
        "Everett/Silvertips, Penticton/Vees, Prince Albert/Raiders,"
        "Seattle/Thunderbirds, Spokane/Chiefs, Swift Current/Broncos,"
        "Tri-City/Americans"),
    "QMJHL": ("BAT=Newfoundland/Regiment",
              "Baie-Comeau/Drakkar, Victoriaville/Tigres"),
    "NCAA": (
        "NWS=Northern Michigan/Wildcats, LKV=Lake Superior State/Lakers,"
        "HBS=Alaska Anchorage/Seawolves, CPC=RPI/Engineers,"
        "NPL=North Dakota/Fighting Hawks, MHU=Denver/Pioneers,"
        "GLU=Minnesota Duluth/Bulldogs, NEU=UMass/Minutemen,"
        "ESU=Clarkson/Golden Knights, KSU=Penn State/Nittany Lions,"
        "NSU=Minnesota/Golden Gophers, BGS=Wisconsin/Badgers,"
        "BOS=Ohio State/Buckeyes, WVS=Michigan/Wolverines,"
        "PSU=Omaha/Mavericks, CSC=Lindenwood/Lions",
        "Air Force/Falcons, Army/Black Knights, Bentley/Falcons,"
        "Canisius/Golden Griffins, Holy Cross/Crusaders,"
        "Niagara/Purple Eagles, RIT/Tigers, Robert Morris/Colonials,"
        "Sacred Heart/Pioneers, Augustana/Vikings, Bemidji State/Beavers,"
        "Bowling Green/Falcons, Ferris State/Bulldogs,"
        "Michigan Tech/Huskies, Minnesota State/Mavericks, Brown/Bears,"
        "Colgate/Raiders, Cornell/Big Red, Dartmouth/Big Green,"
        "Harvard/Crimson, Princeton/Tigers, Quinnipiac/Bobcats,"
        "St. Lawrence/Saints, Union/Garnet Chargers, Yale/Bulldogs,"
        "Boston College/Eagles, Boston University/Terriers,"
        "UConn/Huskies, Maine/Black Bears, UMass Lowell/River Hawks,"
        "Merrimack/Warriors, New Hampshire/Wildcats,"
        "Northeastern/Huskies, Providence/Friars, Vermont/Catamounts,"
        "Michigan State/Spartans, Notre Dame/Fighting Irish,"
        "Arizona State/Sun Devils, Colorado College/Tigers,"
        "Miami/RedHawks, St. Cloud State/Huskies, St. Thomas/Tommies,"
        "Western Michigan/Broncos, Alaska/Nanooks, LIU/Sharks,"
        "Stonehill/Skyhawks"),
    "SHL": (
        "STO=Stockholm/Djurgardens IF, GOT=Gothenburg/Frolunda HC,"
        "MAL=Malmo/Malmo Redhawks, LIN=Linkoping/Linkoping HC,"
        "JON=Jonkoping/HV71, KAR=Umea/IF Bjorkloven, ORE=Orebro/Orebro HK,"
        "LUL=Lulea/Lulea HF, SKE=Skelleftea/Skelleftea AIK,"
        "VAX=Vaxjo/Vaxjo Lakers, ROG=Angelholm/Rogle BK,"
        "FAR=Karlstad/Farjestad BK, BRY=Gavle/Brynas IF,"
        "TIM=Timra/Timra IK", ""),
    "Liiga": (
        "HEL=Helsinki/Jokerit, TAM=Tampere/Ilves, TUR=Turku/TPS,"
        "OUL=Oulu/Karpat, JYV=Jyvaskyla/JYP, KUO=Kuopio/KalPa,"
        "LAH=Lahti/Pelicans, RAU=Rauma/Lukko, POR=Pori/Assat,"
        "VAA=Vaasa/Vaasan Sport, LAP=Lappeenranta/SaiPa,"
        "HAM=Hameenlinna/HPK, ESP=Espoo/Kiekko-Espoo, MIK=Mikkeli/Jukurit,"
        "KOU=Kouvola/KooKoo, JOE=Tampere/Tappara",
        "Helsinki/HIFK"),
    "KHL": (
        "MOS=Moscow/CSKA Moscow, SPB=St. Petersburg/SKA St. Petersburg,"
        "KAZ=Kazan/Ak Bars Kazan, UFA=Ufa/Salavat Yulaev Ufa,"
        "MAG=Magnitogorsk/Metallurg Magnitogorsk,"
        "OMS=Omsk/Avangard Omsk, NOV=Novosibirsk/Sibir Novosibirsk,"
        "YAR=Yaroslavl/Lokomotiv Yaroslavl,"
        "CHE=Chelyabinsk/Traktor Chelyabinsk,"
        "YEK=Yekaterinburg/Avtomobilist Yekaterinburg,"
        "NNV=Nizhny Novgorod/Torpedo Nizhny Novgorod,"
        "MIN=Minsk/Dinamo Minsk, AST=Astana/Barys Astana,"
        "KHA=Khabarovsk/Amur Khabarovsk, VLA=Vladivostok/Admiral Vladivostok,"
        "SOC=Sochi/HC Sochi",
        "Moscow/Dynamo Moscow, Moscow/Spartak Moscow,"
        "Tolyatti/Lada Tolyatti, Cherepovets/Severstal Cherepovets,"
        "Nizhnekamsk/Neftekhimik Nizhnekamsk, Shanghai/Shanghai Dragons"),
    "NL": (
        "ZUR=Zurich/ZSC Lions, BER=Bern/SC Bern, DAV=Davos/HC Davos,"
        "LUG=Lugano/HC Lugano, GEN=Geneva/Geneve-Servette HC,"
        "LAU=Lausanne/Lausanne HC, FRI=Fribourg/Fribourg-Gotteron,"
        "ZUG=Zug/EV Zug, BIE=Biel/EHC Biel, AMB=Ambri/HC Ambri-Piotta,"
        "LAN=Langnau/SCL Tigers, RAP=Rapperswil/Rapperswil-Jona Lakers,"
        "KLO=Kloten/EHC Kloten, AJO=Porrentruy/HC Ajoie", ""),
    "DEL": (
        "BER=Berlin/Eisbaren Berlin, MUN=Munich/Red Bull Munich,"
        "MAN=Mannheim/Adler Mannheim, COL=Cologne/Kolner Haie,"
        "ING=Ingolstadt/ERC Ingolstadt, WOL=Wolfsburg/Grizzlys Wolfsburg,"
        "BRE=Bremerhaven/Pinguins Bremerhaven,"
        "STR=Straubing/Straubing Tigers,"
        "NUR=Nuremberg/Nuremberg Ice Tigers, DUS=Krefeld/Krefeld Pinguine,"
        "ISE=Iserlohn/Iserlohn Roosters, AUG=Augsburg/Augsburger Panther,"
        "SCH=Schwenningen/Schwenninger Wild Wings,"
        "FRA=Frankfurt/Lowen Frankfurt", ""),
    "CZE": (
        "PRA=Prague/Sparta Praha, BRN=Brno/Kometa Brno,"
        "OST=Ostrava/HC Vitkovice, PLZ=Plzen/Skoda Plzen,"
        "LIB=Liberec/Bili Tygri Liberec, PAR=Pardubice/Dynamo Pardubice,"
        "HRA=Hradec Kralove/Mountfield HK,"
        "CES=Ceske Budejovice/Motor Ceske Budejovice,"
        "KAR=Karlovy Vary/Energie Karlovy Vary, OLO=Olomouc/HC Olomouc,"
        "ZLI=Mlada Boleslav/BK Mlada Boleslav, KLA=Kladno/Rytiri Kladno,"
        "LIT=Litvinov/Verva Litvinov, TRI=Trinec/Ocelari Trinec", ""),
    "Allsvenskan": (
        "STO=Stockholm/AIK, SOD=Sodertalje/Sodertalje SK,"
        "VAS=Vasteras/VIK Vasteras, UPP=Uppsala/Almtuna IS,"
        "KAR=Karlskoga/BIK Karlskoga, OST=Ostersund/Ostersunds IK,"
        "TIN=Tingsryd/Tingsryds AIF, VIM=Vimmerby/Vimmerby HC,"
        "KAL=Kalmar/Kalmar HC, NYB=Nybro/Nybro Vikings,"
        "MOR=Mora/Mora IK, OSK=Oskarshamn/IK Oskarshamn,"
        "BJO=Leksand/Leksands IF, MOD=Ornskoldsvik/Modo Hockey", ""),
    "Mestis": ("HEL=Kerava/KJT", ""),
    "DEL2": ("DRE=Dresden/Dresdner Eislowen, KRE=Dusseldorf/Dusseldorfer EG,"
             "KAU=Memmingen/ECDC Memmingen", ""),
    "NAHL": (
        "TOP=Elmira/Aviators, MAI=Danbury/Hat Tricks",
        "Maryland/Black Bears, New Hampshire/Mountain Kings,"
        "Northeast/Generals, Philadelphia/Rebels,"
        "Kenai River/Brown Bears, Minnesota/Mallards,"
        "Minnesota/Wilderness, Wisconsin/Windigo,"
        "Billings/Cattle Punchers, Grand Junction/River Hawks,"
        "Idaho Falls/Spud Kings, Ogden/Mustangs, Pueblo/Peppers,"
        "El Paso/Rhinos, Houston/Bulls, Lone Star/Brahmas,"
        "New Mexico/Ice Wolves, Oklahoma/Warriors, St. Cloud/Norsemen,"
        "Watertown/Shamrocks"),
    "ECHL": (
        "UTA=Trenton/Ironhawks",
        "Adirondack/Thunder, Greensboro/Gargoyles,"
        "Trois-Rivieres/Lions, Worcester/Railers,"
        "South Carolina/Stingrays, New Mexico/Goatheads"),
}

# Clubs that reach the playoffs, where it is not eight.
PLAYOFF_CLUBS = {"OHL": 16, "WHL": 16, "QMJHL": 16, "NCAA": 16,
                 "KHL": 16, "ECHL": 16}


def rows(text):
    """"[ID=]City/Name, ..." as [(id or None, city, name)]."""
    out = []
    for part in filter(None, (r.strip() for r in text.split(","))):
        cid, _, club = part.rpartition("=")
        city, name = club.split("/")
        out.append((cid or None, city.strip(), name.strip()))
    return out


def prospect_environments():
    """{code: environment} in prospect_development's shape."""
    return {code: dict(row["env"]) for code, row in MORE_LEAGUES.items()}


def codes_on(route):
    return tuple(c for c, row in MORE_LEAGUES.items()
                 if row["route"] == route)


# Country each of the larger leagues is listed under.
_COUNTRY = {
    "OHL": "Canada", "WHL": "Canada", "QMJHL": "Canada", "CJHL": "Canada",
    "USHL": "USA", "NAHL": "USA", "NCAA": "USA", "ECHL": "USA",
    "J20": "Sweden", "SHL": "Sweden", "Allsvenskan": "Sweden",
    "U20FIN": "Finland", "Liiga": "Finland", "Mestis": "Finland",
    "MHL": "Russia", "KHL": "Russia", "VHL": "Russia",
    "CZE-U20": "Czechia", "CZE": "Czechia", "SVK": "Slovakia",
    "NL": "Switzerland", "DEL": "Germany", "ICEHL": "Austria",
}


def country_of(code):
    row = MORE_LEAGUES.get(code)
    return row["country"] if row else _COUNTRY.get(code, "")


# How the league lists are grouped on screen: (heading, codes).
GROUPS = (
    ("North American pro", ("ECHL", "SPHL", "FPHL")),
    ("College and junior, North America",
     ("NCAA", "OHL", "WHL", "QMJHL", "USHL", "CJHL", "NAHL", "NCDC")),
    ("European top leagues",
     ("KHL", "SHL", "Liiga", "NL", "DEL", "CZE", "SVK", "ICEHL", "NOR",
      "DEN", "BLR", "KAZ", "EIHL", "Magnus", "PHL", "LAT", "UKR", "BeNe",
      "Erste", "AlpsHL")),
    ("European second and third tiers",
     ("VHL", "Allsvenskan", "HockeyEttan", "Mestis", "DEL2", "SL", "CZE2")),
    ("European junior",
     ("MHL", "J20", "U20FIN", "CZE-U20", "DNL", "U20-Elit", "SVK-U20")),
    ("Asia", ("ALIH",)),
)
