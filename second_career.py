# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""What a player becomes when he stops playing, and who he stays loyal to.

Chris, 2027-01-02: retired players become coaches, scouts and managers,
and it means something. A ten-year man who respects his GM and becomes
his assistant is not a stranger from the market. A Quebec-born Canadiens
legend behind the Montreal bench has a city behind him and a longer
leash, and the microphones will either suit him or eat him alive.

Everything here hangs on plain values kept on the staff member, so it is
saved with him: ``played_for`` {club: seasons}, ``birthplace``,
``legend`` (0-1), ``gm_tie`` {"team", "gm", "respect"} and the bonds he
had as a player.
"""
import random


def _n(man, name, default=60.0) -> float:
    value = getattr(man, name, None)
    return float(default if value is None else value) / 100.0


def _clamp(value, low=0.0, high=1.0) -> float:
    return max(low, min(high, value))


def _club(team) -> str:
    return team if isinstance(team, str) else str(
        getattr(team, "team_name", "") or "")


def _gm(team) -> str:
    return str(getattr(team, "gm_name", "") or "")


# --- the career he had ------------------------------------------------------

def clubs_of(player, teams) -> dict:
    """{club name: NHL seasons he played there}, longest first."""
    from game_classes import _team_abbr_safe
    names = {_team_abbr_safe(t.team_name): t.team_name for t in teams}
    seasons = {}
    for row in getattr(player, "season_history", None) or ():
        club = names.get(row.get("team"))
        if club:
            seasons.setdefault(club, set()).add(row.get("season"))
    return dict(sorted(((c, len(s)) for c, s in seasons.items()),
                       key=lambda kv: -kv[1]))


def legend_of(snap, clubs) -> tuple:
    """(club, 0-1): where he is a legend and how big a one. Cups, awards
    and the captaincy count through the same score the Hall reads."""
    import immortality
    if not clubs:
        return "", 0.0
    club, years = next(iter(clubs.items()))
    score = immortality.career_score(snap)
    size = _clamp((score - 25.0) / 45.0) * _clamp(years / 9.0)
    return (club, round(size, 2)) if size >= .2 else ("", 0.0)


def boyhood_team(player, teams) -> str:
    """The club a boy from there grows up with: his own city, else his
    own state or province. "" when there isn't one."""
    from trade_engine import _birth_locale, _team_locale
    city = str(getattr(player, "birthplace", "") or "").split(",")[0]
    region, _country = _birth_locale(player)
    near = []
    for team in teams:
        home = str(getattr(team, "city", "") or "")
        if home and home.lower() == city.strip().lower():
            return team.team_name
        if region and _team_locale(team)[0] == region:
            near.append(team.team_name)
    dice = random.Random(f"boyhood-{getattr(player, 'id', '')}")
    return dice.choice(sorted(near)) if near else ""


def respect_for(player, team) -> float:
    """0-1: what he thinks of the man who runs the club he finished with:
    how he felt there at the end, how long he stayed, and his loyalty."""
    years = float(getattr(player, "_club_years", 0) or 0)
    felt = (_n(player, "morale", 65) + _n(player, "happiness", 65)) / 2
    return round(_clamp(1.5 * (felt - .45) + .035 * min(10.0, years)
                        + .5 * (_n(player, "loyalty", 50) - .5)), 2)


# --- what he becomes --------------------------------------------------------

def wishes(player) -> dict:
    """{role name: weight}: where this man belongs after hockey."""
    position = str(getattr(getattr(player, "primary_position", None),
                           "name", "")).upper()
    lead, brain = _n(player, "leadership"), _n(player, "hockey_iq")
    teach = (_n(player, "teamwork") + _n(player, "coachability")) / 2
    drive = _n(player, "determination")
    calm = _n(player, "composure")
    show = (_n(player, "flair") + _n(player, "confidence")) / 2
    out = {
        "Assistant Coach": 2.4 * max(.05, lead + brain - 1.05),
        "Skills Coach": 1.3 * max(.05, teach + show - 1.15),
        "Assistant General Manager": 1.5 * max(
            .0, brain + calm + drive - 1.85) * (1.0 + getattr(
                player, "_legend_size", 0.0)),
        "Professional Scout": 1.4 * max(.05, brain - .45),
        "Amateur Scout": 1.1 * max(.05, 1.15 - show),
        "Advance Scout": .5 * max(.05, brain - .5),
        "Power Play Coach": .5 * max(.0, show + brain - 1.35),
        "Penalty Kill Coach": .5 * max(
            .0, _n(player, "defensive_awareness") + brain - 1.35),
        "Video Coach": .3 * max(.05, brain - .5),
    }
    if "GOALIE" in position:
        out = {"Goalie Coach": 3.0, "Professional Scout": .5,
               "Amateur Scout": .4,
               "Assistant General Manager":
                   out["Assistant General Manager"]}
    return out


def choose_role(player, rng):
    from game_classes import StaffRole
    options = wishes(player)
    name = rng.choices(list(options), weights=list(options.values()))[0]
    return StaffRole(name)


def remember(staff, player, league, snap=None) -> None:
    """Carry his life over: where he's from, where he played, who he
    liked, who he respected, and how he handles people."""
    import immortality
    teams = [t for t in getattr(league, "teams", None) or []
             if getattr(t, "league_name", "") in (
                 "", "National Hockey League")]
    last = str(getattr(player, "last_team_name", "") or "")
    snap = snap or immortality.snapshot_player(player, last, 0)
    clubs = clubs_of(player, teams)
    staff.played_for = clubs
    staff.birthplace = str(getattr(player, "birthplace", "") or "")
    staff.nationality = getattr(player, "nationality", staff.nationality)
    for name in ("confidence", "composure", "flair", "pressure_player",
                 "adaptability", "loyalty"):
        value = getattr(player, name, None)
        if value is not None:
            setattr(staff, name, int(value))
    club, size = legend_of(snap, clubs)
    staff.legend = size
    if club:
        staff.icon_team = club
        staff.icon_level = "icon" if size >= .6 else "star"
    boyhood = boyhood_team(player, teams)
    staff.favorite_team = boyhood or next(iter(clubs), "") or last
    staff.connections = [c for c, years in clubs.items()
                         if years >= 2][:4] or staff.connections
    staff.relationships = {
        who: value for who, value in (
            getattr(player, "relationships", None) or {}).items()
        if abs(value) >= 35}
    team = next((t for t in teams if t.team_name == last), None)
    if team is not None:
        player._club_years = clubs.get(last, 0)
        staff.gm_tie = {"team": last, "gm": _gm(team),
                        "respect": respect_for(player, team)}


# --- what it is worth -------------------------------------------------------

def legend_at(staff, club) -> float:
    """0-1: how big a name he is in that town, from either career: the
    one he played there, or the Cups and years he put in behind the bench
    or upstairs, as Scotty Bowman did."""
    if not club:
        return 0.0
    size = 0.0
    if getattr(staff, "icon_team", "") == club:
        size = float(getattr(staff, "legend", 0.0) or 0.0) or (
            1.0 if getattr(staff, "icon_level", "") == "icon" else .5)
    made = 0.0
    for row in getattr(staff, "career_record", None) or ():
        if not isinstance(row, dict) or row.get("team") != club:
            continue
        lead = 1.0 if row.get("role") in (
            "Head Coach", "General Manager") else .3
        made += lead * (.025 + .28 * ("Won" in str(row.get("playoff", "")))
                        + .08 * bool(row.get("jack_adams")))
    return _clamp(max(size, made))


def gm_respect(staff, team) -> float:
    """0-1: his respect for the man who still runs that club."""
    tie = getattr(staff, "gm_tie", None) or {}
    if tie.get("team") != _club(team) or tie.get("gm") != _gm(team):
        return 0.0
    return float(tie.get("respect", 0.0) or 0.0)


def belonging(staff, team) -> tuple:
    """(0-1, words): how much that club is his."""
    club = _club(team)
    years = int((getattr(staff, "played_for", None) or {}).get(club, 0))
    respect = gm_respect(staff, team)
    share = .55 * _clamp(years / 9.0) + .45 * respect
    share += .25 * legend_at(staff, club)
    if respect >= .6 and years:
        words = f"played {years} seasons there and thinks the world of its GM"
    elif years >= 4:
        words = f"played {years} seasons there"
    else:
        words = "respects the GM" if respect >= .6 else ""
    return _clamp(share), words


def starting_trust(staff, team) -> float:
    """What a new man thinks of the GM who hired him, 70 for a stranger."""
    return min(95.0, 70.0 + 25.0 * gm_respect(staff, team))


def backing(coach, team) -> float:
    """0-1: how far the town stands behind him before he wins a game: a
    legend of the club, a local boy, a man who wore the sweater. More in
    a hockey town, where they remember."""
    if coach is None:
        return 0.0
    from trade_engine import _birth_locale, _team_locale
    from where_to_live import spotlight
    club, share = _club(team), 0.0
    legend = legend_at(coach, club)
    if legend >= .2:
        share += .3 + .4 * legend
    else:
        share += .2 * _clamp(int((getattr(
            coach, "played_for", None) or {}).get(club, 0)) / 8.0)
    region = _birth_locale(coach)[0] if getattr(
        coach, "birthplace", "") else ""
    if region and region == _team_locale(team)[0]:
        share += .22
    elif club and getattr(coach, "favorite_team", "") == club:
        share += .10
    return _clamp(share * spotlight(team) ** 1.5)


#: Points of trust a town's favourite can lose before the chair is hot.
LEASH = 14.0


def leash(coach, team) -> float:
    return LEASH * backing(coach, team)


def media_ease(coach, team) -> float:
    """-1 to 1: how the job in front of the microphones goes. A confident,
    adaptable man who can talk makes a big market work for him, a local
    hero even more so. For one who can't, every bit of it is weight."""
    from where_to_live import spotlight
    able = (.40 * _n(coach, "media_handling", 60)
            + .25 * _n(coach, "adaptability", 60)
            + .25 * _n(coach, "confidence", getattr(
                coach, "determination", 60) or 60)
            + .10 * (1.0 - _n(coach, "controversy", 30)))
    weight = spotlight(team) ** 2 * (1.0 + .5 * backing(coach, team))
    return _clamp(3.2 * (able - .62) * weight, -1.0, 1.0)


def staff_friend(player, team) -> tuple:
    """(0-1, words): an old teammate on that club's staff he trusts. An
    assistant GM who was one of them opens doors."""
    best, words = 0.0, ""
    for man in getattr(team, "staff", None) or ():
        bond = (getattr(man, "relationships", None) or {}).get(
            getattr(player, "id", None), 0)
        if bond < 35:
            continue
        role = str(getattr(getattr(man, "role", None), "value", ""))
        weight = {"Assistant General Manager": 1.0, "Head Coach": 1.0,
                  "General Manager": 1.0}.get(role, .5)
        if bond / 100.0 * weight > best:
            best = bond / 100.0 * weight
            words = f"he trusts {man.first_name} {man.last_name} there"
    return best, words


def room_voice(team) -> float:
    """0-1: how much an assistant GM who was one of them helps when a
    player sits down to talk: they trust him, and he trusts the GM."""
    best = 0.0
    for man in getattr(team, "staff", None) or ():
        if str(getattr(getattr(man, "role", None), "value", "")) != \
                "Assistant General Manager" or getattr(
                    man, "assignment", "nhl") != "nhl":
            continue
        best = max(best, belonging(man, team)[0] * (
            .5 + .5 * _n(man, "man_management")))
    return round(best, 2)


# --- telling the GM ---------------------------------------------------------

def a_role(staff) -> str:
    role = str(getattr(getattr(staff, "role", None), "value", "a coach"))
    role = role if role.isupper() else role[0].lower() + role[1:]
    role = role.replace("general manager", "GM").replace(
        "general Manager", "GM").replace("assistant General Manager",
                                         "assistant GM")
    return ("an " if role[0] in "aeiou" else "a ") + role.lower().replace(
        " gm", " GM")


def ask_letter(staff, team, snap) -> dict:
    """{"subject", "text"}: one of your own men is done playing and would
    like to stay in the game, with you if he can."""
    years = int((getattr(staff, "played_for", None) or {}).get(
        _club(team), 0))
    name = f"{staff.first_name} {staff.last_name}"
    respect = gm_respect(staff, team)
    text = f"{name} has played his last game. {snap.get('games', 0)} games, " \
        + (f"{snap.get('wins', 0)} wins" if snap.get("goalie")
           else f"{snap.get('points', 0)} points") \
        + (f", {years} seasons with us." if years > 1 else ".")
    text += f"\n\nHe wants to stay in hockey as {a_role(staff)}. "
    text += ("He'd love to do it here, with you: he trusts you, and he'll "
             "turn down other clubs to stay." if respect >= .6 else
             "He would listen if we called." if respect >= .35 else
             "He hasn't asked about a job here.")
    if getattr(staff, "icon_team", "") == _club(team):
        text += " The fans here will never forget him."
    return {"subject": f"{name} retires", "text": text + (
        "\n\nYou'll find him with the other free staff, in Free Agents.")}
