# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""How good a power play is tonight: the men, the setup and the night.

Chris, 2027-01-02: a setup should depend on your players, the system and
the circumstances, like everything else here. Talent is not in this file:
better men already shoot, pass and win pucks better in every engine. This
is the rest of it, a multiplier of about 0.84 to 1.16 on power-play
chances, near 1.0 for an ordinary club on an ordinary night.

The setup's own numbers and the penalty kill that answers it stay in
tactics.matchup_modifiers.
"""
import itertools
import random

#: What each place in a setup asks for, best man for the job in each.
PLACES = {
    "umbrella": ("qb", "point", "shot", "net", "net"),
    "one_three_one": ("qb", "shot", "shot", "bumper", "net"),
    "overload": ("qb", "bumper", "bumper", "shot", "net"),
    "spread": ("point", "point", "shot", "bumper", "net"),
    "net_crash": ("net", "net", "net", "qb", "bumper"),
    "shoot_first": ("point", "point", "shot", "shot", "net"),
    "motion": ("skate", "skate", "skate", "qb", "shot"),
}
#: (mean, spread) of each job among the men on NHL first units, so a job
#: everyone is good at doesn't make its setups look better.
USUAL = {"qb": (.853, .091), "point": (.711, .051), "shot": (.801, .085),
         "net": (.813, .085), "bumper": (.847, .076), "skate": (.740, .054)}
#: How well each setup sits with an NHL five on average: a setup that asks
#: for five different jobs is easier to fill than three net-front men.
EASY = {"umbrella": .014, "one_three_one": .002, "overload": .002,
        "spread": .038, "net_crash": -.031, "shoot_first": .010,
        "motion": -.028}
#: What an ordinary club's parts add up to, so the league stays level.
LEVEL = .010
#: The most each part is worth.
FIT, FORM, MORALE, KNOW_HOW = .08, .04, .03, .05
HOME = .012
MOST = .16
RECENT = 10         # games of power plays that count as form
USUAL_RATE = .20    # what a league-average power play scores


def _num(obj, name, default):
    value = getattr(obj, name, None)
    return float(default if value is None else value)


def _clamp(value, most):
    return max(-most, min(most, value))


def first_unit(team) -> list:
    """The five who start it: the ones you named, else the best four
    forwards and the best defenseman, as the engines pick them."""
    from line_chemistry import _is_dman, _overall
    roster = [p for p in getattr(team, "roster", None) or ()
              if not getattr(p, "is_injured", False)]
    ids = {getattr(p, "id", id(p)): p for p in roster}
    lineup = getattr(team, "lineup", None) or {}
    named = []
    for slot in ("PP1_LW", "PP1_C", "PP1_RW", "PP1_D1", "PP1_D2"):
        man = ids.get(getattr(lineup.get(slot), "id", None))
        if man is not None and not any(man is m for m in named):
            named.append(man)
    if len(named) >= 4:
        return named
    skaters = sorted((p for p in roster if "GOAL" not in str(
        getattr(p, "primary_position", "")).upper()),
        key=lambda p: -_overall(p))
    defense = [p for p in skaters if _is_d(p) or _is_dman(p)]
    forwards = [p for p in skaters if not any(p is d for d in defense)]
    return forwards[:4] + defense[:1]


def _is_d(player) -> bool:
    return "DEFEN" in str(getattr(player, "primary_position", "")).upper()


def jobs_of(player) -> dict:
    """{job: how well he does it, in spreads from the usual man}."""
    import line_chemistry as lc
    shot = lc._comp(player, lc._C_FINISH) / 100
    skate = lc._comp(player, lc._C_SKATE) / 100
    raw = {"qb": lc._pp_point_qb(player), "shot": lc._pp_one_timer(player),
           "net": lc._pp_net_front(player), "bumper": lc._pp_bumper(player),
           "skate": skate,
           "point": .55 * _num(player, "slap_shot", 70) / 100
           + .30 * shot + (.15 if _is_d(player) else .05)}
    return {job: (value - USUAL[job][0]) / USUAL[job][1]
            for job, value in raw.items()}


def _seated(men, places):
    """(score, [(place, man)]) for the best way to seat these men."""
    best = (None, [])
    for order in itertools.permutations(range(len(men)), len(places)):
        score = sum(men[i][1][place] for i, place in zip(order, places))
        if best[0] is None or score > best[0]:
            best = (score, [(place, men[i][0])
                            for i, place in zip(order, places)])
    return best[0] / len(places), best[1]


def fits(team) -> dict:
    """{setup: how much better or worse it suits these five than the other
    setups would, -FIT to FIT}. It is about the match, not the talent."""
    men = [(p, jobs_of(p)) for p in first_unit(team)][:5]
    if len(men) < 4:
        return {}
    scores = {setup: _seated(men, places[:len(men)])[0]
              for setup, places in PLACES.items()}
    middle = sum(scores.values()) / len(scores)
    return {setup: _clamp(.16 * (score - middle) - EASY[setup], FIT)
            for setup, score in scores.items()}


# --- what the last weeks left behind ----------------------------------------

def remember(team, goals, chances) -> None:
    """After a game: how it went, and who has been doing it together."""
    room = getattr(team, "dressing_room", None)
    if not isinstance(room, dict):
        room = team.dressing_room = {}
    log = list(room.get("pp_log") or [])
    log.append([int(goals or 0), int(chances or 0)])
    import tactics
    setup = tactics.team_tactics(team).get("pp", "umbrella")
    tried = room.setdefault("pp_tried", {})
    row = tried.setdefault(setup, [0, 0])
    row[0] += int(goals or 0)
    row[1] += int(chances or 0)
    if row[1] > 160:            # last season's news counts for less
        row[:] = [row[0] // 2, row[1] // 2]
    room["pp_log"] = log[-RECENT:]
    men = sorted(str(getattr(p, "id", "")) for p in first_unit(team))
    last = room.get("pp_unit") or {}
    same = len(set(men) & set(last.get("men") or ()))
    room["pp_unit"] = {"men": men, "games": int(
        last.get("games", 0) or 0) + 1 if same >= 4 else 1}


#: Chances a coach wants to see before he judges a setup, and the rates
#: he calls failing and working.
ENOUGH, FAILING, WORKING = 30, .14, .21


def _coach_eye(coach) -> float:
    """0-1: how much of the match between men and setup he can see."""
    values = [v for v in (getattr(coach, a, None) for a in (
        "tactical_knowledge", "tactics", "overall")) if isinstance(
            v, (int, float))]
    return max(0.0, min(1.0, ((values[0] if values else 65) - 50) / 45.0))


def _next_setup(team, coach, now, rng) -> str:
    """What he tries instead: what has worked here, what he likes, what
    he thinks he sees, and a good deal of guessing."""
    import tactics
    room = team.dressing_room
    likes = tactics.ensure_coach_tactics(coach, team).get("pp")
    eye, suits = _coach_eye(coach), fits(team)
    best = None
    for setup in PLACES:
        if setup == now:
            continue
        goals, chances = (room.get("pp_tried") or {}).get(setup, (0, 0))
        score = ((goals + 6.0) / (chances + 30.0) - .20
                 + (.05 if setup == likes else 0.0)
                 + .5 * eye * suits.get(setup, 0.0) + rng.gauss(0, .045))
        if best is None or score > best[0]:
            best = (score, setup)
    return best[1]


def coach_decides(team, rng=None) -> str:
    """After a game, when the coach owns the whiteboard: does he change
    the power play? He goes by results, not by what should work. A new
    man changes what was failing under the last one even if it suits the
    players on paper. Returns the new setup or ""."""
    import tactics
    if tactics.get_tactics_control(team) != "coach":
        return ""
    coach = tactics._coach_for(team)
    if coach is None:
        return ""
    rng = rng or random
    room = team.dressing_room
    now = tactics.team_tactics(team).get("pp", "umbrella")
    who, was = str(getattr(coach, "id", "")), room.get("pp_coach")
    room["pp_coach"] = who
    goals, chances = (room.get("pp_tried") or {}).get(now, (0, 0))
    rate = goals / chances if chances else USUAL_RATE
    fresh = was is not None and was != who
    if fresh:
        likes = tactics.ensure_coach_tactics(coach, team).get("pp")
        if chances < 12:
            go = False                      # his own already, or no record
        elif rate < .17:
            go = rng.random() < .85
        else:                               # it works: some men still must
            go = likes != now and rate < .24 and rng.random() < .35
    else:
        go = chances >= ENOUGH and rate < FAILING and rng.random() < .15
    if not go:
        return ""
    new = _next_setup(team, coach, now, rng)
    if not tactics.set_team_system(team, "pp", new, mid_game=True):
        return ""
    room["pp_change"] = {"from": now, "to": new, "goals": goals,
                         "chances": chances, "new_coach": fresh,
                         "coach": getattr(coach, "full_name", None)
                         or getattr(coach, "name", "The coach")}
    return new


def results(team) -> dict:
    """What anybody can see: {"last": [goals, chances], "tried": {setup:
    [goals, chances]}, "change": {...} or None}."""
    room = getattr(team, "dressing_room", None) or {}
    log = room.get("pp_log") or []
    return {"last": [sum(g for g, _ in log), sum(c for _, c in log)],
            "games": len(log), "tried": dict(room.get("pp_tried") or {}),
            "change": room.get("pp_change")}


def _form(room) -> float:
    log = room.get("pp_log") or []
    goals, chances = sum(g for g, _ in log), sum(c for _, c in log)
    return _clamp(.6 * (goals - USUAL_RATE * chances) / (chances + 25.0),
                  FORM)


def reading(team, home=None) -> list:
    """[(share, words)] for everything about tonight, the biggest first.
    For the engines and the tests. Never shown in the game: whether a
    setup works is for the coach and the GM to find out from results
    (Chris, 2027-01-02).
    home: True, False, or None when there is no game."""
    import reputation_system as rs
    import tactics
    from attribute_composites import nerve_of
    setup = tactics.team_tactics(team).get("pp", "umbrella")
    men = first_unit(team)
    room = getattr(team, "dressing_room", None) or {}
    parts = []
    fit = fits(team).get(setup, 0.0)
    parts.append((fit, "The setup suits these five" if fit >= 0 else
                  "The setup doesn't suit these five"))
    known = _num(team, "tactics_familiarity", 85)
    parts.append((_clamp((known - 85) / 100 * .08, KNOW_HOW),
                  "They know it by heart" if known >= 85
                  else "They are still learning the system"))
    form = _form(room)
    parts.append((form, "Hot lately" if form >= 0 else "Cold lately"))
    if men:
        mood = sum(_num(p, "morale", 72) for p in men) / len(men)
        parts.append((_clamp((mood - 72) / 27 * MORALE, MORALE),
                      "In good spirits" if mood >= 72 else "Low morale"))
        # A man up, everybody is watching: nerve, focus and steadiness.
        calm = sum(nerve_of(p) for p in men) / len(men)
        parts.append((_clamp(.06 * calm, .03),
                      "Calm with the puck" if calm >= 0
                      else "They grip the stick too tight"))
        pairs = list(itertools.combinations(men, 2))
        bond = sum(float((getattr(a, "relationships", None) or {}).get(
            getattr(b, "id", None), 0)) for a, b in pairs) / max(1, len(pairs))
        parts.append((_clamp(bond / 100 * .06, .02),
                      "They get along" if bond >= 0
                      else "They don't get along"))
        coach = rs._head_coach_of(team)
        if coach is not None:
            heard = [rs.player_coach_response(p, coach)["label"] for p in men]
            with_him = heard.count("Bought in") - sum(
                h in ("Tuning out", "Quit on coach") for h in heard)
            if with_him:
                parts.append((_clamp(.004 * with_him, .02),
                              "Behind the coach" if with_him > 0 else
                              "Not listening to the coach"))
    games = int((room.get("pp_unit") or {}).get("games", 0) or 0)
    if room.get("pp_unit"):
        parts.append((.03 * min(games, 12) / 12 - .02,
                      "Used to each other" if games >= 8
                      else "New to each other"))
    if home is not None:
        parts.append((HOME if home else -HOME,
                      "Last change and the crowd" if home else "On the road"))
    return sorted(parts, key=lambda part: -abs(part[0]))


def edge(team, home=None) -> float:
    """The multiplier on tonight's power-play chances."""
    return 1.0 + _clamp(sum(
        share for share, _ in reading(team, home)) - LEVEL, MOST)


def tonight(home_team, away_team) -> dict:
    """{"home": multiplier, "away": multiplier}, asked once a game."""
    out = {}
    for side, team in (("home", home_team), ("away", away_team)):
        try:
            out[side] = edge(team, side == "home")
        except Exception:       # a stand-in club without the real parts
            out[side] = 1.0
    return out
