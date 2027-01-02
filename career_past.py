"""The seasons a man played before the career you started.

A new world dealt every player one line: last season. A 35-year-old star had
76 NHL games, nobody was near a milestone, 25-year-olds led the rookies, and
no retiring great had a case for the Hall. This deals the years before that
one, working back along the usual climb and decline from what he is today.

The rows sit in ``season_history`` in front of last season's, marked
``prior_seeded`` like it, so every page and system that reads a career reads
these too. Seeded by player id: the same man always gets the same past.
"""
import random

# How far below his best a man usually is, by age.
_ARC = ((18, -14), (19, -11), (20, -8), (21, -6), (22, -4), (23, -2.5),
        (24, -1.5), (25, -.5), (26, 0), (29, 0), (30, -.3), (31, -.8),
        (32, -1.5), (33, -2.5), (34, -3.5), (35, -4.5), (36, -6), (37, -7),
        (38, -8.5), (39, -10), (40, -11.5), (45, -18))
# Seasons that were cut short, as a share of the full schedule.
_SHORT = {2012: 0.585, 2019: 0.85, 2020: 0.68}
# A regular in the best league rates about this much; below it he was
# in the minors or abroad, which is not part of an NHL record.
_NHL_LEVEL = 66
_FLAT = {"gp": "career_games", "g": "career_goals", "a": "career_assists",
         "pim": "career_penalty_minutes", "shots": "career_shots",
         "w": "career_wins", "l": "career_losses", "so": "career_shutouts",
         "sv": "career_saves", "ga": "career_goals_against",
         "sa": "career_shots_against"}


def _clubs_in(season, clubs):
    """The clubs that were in the league that autumn."""
    gone = {"VGK": 2017, "SEA": 2021}
    return ["ARI" if c == "UTA" and season < 2024 else c for c in clubs
            if season >= gone.get(c, 0)]


def _spells(rng, seasons, now, clubs, star, tenure):
    """Which club he was with each season, newest first."""
    out, club, left = {}, now, tenure
    for season in seasons:
        here = _clubs_in(season, clubs) or [now]
        if club == "UTA" and season < 2024:
            club = "ARI"
        if left <= 0 or club not in here:
            others = [c for c in here if c != club]
            if club not in here or others and not (
                    star and rng.random() < 0.55):
                club = rng.choice(others or here)
            left = rng.randint(2, 7 if star else 5)
        out[season] = club
        left -= 1
    return out


def seed_past(player, clubs, club=""):
    """Put his earlier NHL seasons on record. True if he has any.

    ``clubs`` are the top league's club codes and ``club`` his own, or the
    parent of the minor-league side he is on. A man whose record does not
    open with one season dealt at the start of the career is left alone.
    """
    from database_generator import season_line
    rows = getattr(player, "season_history", None) or []
    if not rows or not rows[0].get("prior_seeded") or (
            len(rows) > 1 and rows[1].get("prior_seeded")):
        return False
    last = int(rows[0]["season"])
    stats = getattr(player, "stats", None)
    since = len({r.get("season") for r in rows}) - 1
    age = int(getattr(player, "age", 0) or 0) - 1 - since   # last season
    first_age = 18
    if age <= first_age:
        return False
    from database_generator import _interp_pts
    rng = random.Random(f"career-past|{getattr(player, 'id', '')}")
    pos = getattr(getattr(player, "primary_position", None), "value", "")
    best = float(player.overall_rating()) - _interp_pts(_ARC, age + 1 + since)
    best = min(best, 97.0)
    # Not everyone arrives on time: some were late, most were not.
    late, grown = rng.choice((0, 0, 0, 1, 1, 2, 3)), 25
    if pos == "G":          # goalies get their net later than anyone
        late, grown = late + 3, 28
    seasons = [last - back for back in range(1, age - first_age + 1)]
    dealt = str(getattr(player, "team_tenure", "") or "")
    tenure = (rng.randint(3, 8) if "+" in dealt else
              int(dealt[0]) - 1 if dealt[:1].isdigit() else 0)
    if club not in clubs:
        club, tenure = rng.choice(list(clubs)), rng.randint(1, 3)
    spells = _spells(rng, seasons, club, clubs, best >= 84, tenure)
    past = []
    for back, season in enumerate(seasons, 1):
        then = age - back
        rating = best + _interp_pts(_ARC, then - (late if then < grown else 0)) \
            + rng.gauss(0, 1.2)
        if rating < _NHL_LEVEL + (4 if then < 20 else 0):
            continue
        line = season_line(rng, rating, pos, then,
                           _SHORT.get(season, 1.0))
        if line is None:
            continue
        past.append({
            "season": season, "team": spells[season],
            "gp": line.games_played, "g": line.goals, "a": line.assists,
            "pim": line.penalties_in_minutes, "shots": line.shots,
            "w": line.wins, "l": line.losses, "sv": line.saves,
            "sa": line.shots_against, "ga": line.goals_against,
            "so": line.shutouts, "prior_seeded": True})
    past.reverse()
    player.season_history = past + rows
    nhl = [r for r in past + rows[:1] if r.get("team") in clubs
           or r.get("team") == "ARI"]
    for key, attr in _FLAT.items():
        now = int(getattr(player, attr, 0) or 0)
        live = int(getattr(stats, "games_played", 0) or 0) if key == "gp" else 0
        now = max(now, sum(int(r.get(key, 0) or 0) for r in rows) + live)
        setattr(player, attr, now + sum(r[key] for r in past))
    player.career_points = player.career_goals + player.career_assists
    games = sum(r["gp"] for r in nhl)
    if since or int(getattr(stats, "games_played", 0) or 0):
        player.nhl_games_played = max(
            games, int(getattr(player, "nhl_games_played", 0) or 0))
    elif nhl:
        player.nhl_games_played = games
    # Rookie status and the years that count toward free agency.
    before = list(getattr(player, "prior_nhl_gp", None) or [])
    player.prior_nhl_gp = ([r["gp"] for r in nhl] + before)[-5:]
    full = sum(1 for r in nhl if r["gp"] >= 30)
    player.seasons_played = max(
        int(getattr(player, "seasons_played", 0) or 0), full + since)
    if full:
        player.is_rookie = False
    return bool(past)


def seed_league(league):
    """Give everyone in the top league's organizations his past."""
    from game_classes import _team_abbr_safe
    from nhl_teams import NHL_TEAMS
    top = [t for t in getattr(league, "teams", None) or []
           if getattr(t, "league_name", "") == "National Hockey League"]
    codes = [_team_abbr_safe(t.team_name) for t in top]
    real = {_team_abbr_safe(n) for n in NHL_TEAMS}
    if not set(codes) & real:
        codes = list(dict.fromkeys(codes))
    seen, dealt = set(), 0
    groups = [(lst, _team_abbr_safe(t.team_name)) for t in top
              for lst in (t.roster, getattr(t, "ahl_roster", None),
                          getattr(t, "prospects", None))]
    groups.append((getattr(league, "free_agents", None), ""))
    for men, club in groups:
        for man in men or ():
            if id(man) in seen:
                continue
            seen.add(id(man))
            dealt += seed_past(man, codes, club)
    return dealt
