"""What is on a player's mind: the things the game already moves his mood
with, in words. Reads only; nothing here changes a player.

Each line comes from the rule that moves it: ice time against his squad
status and his home and market (manager_career), the coach and settling in
(reputation_system, dressing_room), and results (dressing_room's usual mood).
"""
import importlib

#: At or under this, or with a standing complaint, he is on your list.
LOW_MOOD = 45

_STATUS = {"Star Player": "a star", "Key Player": "a key player",
           "Regular Starter": "a regular", "Rotation": "a rotation player",
           "Prospect": "a prospect", "Surplus": "spare"}


def _num(obj, name, default=0.0):
    try:
        v = getattr(obj, name, None)
        return float(default if v is None else v)
    except (TypeError, ValueError):
        return float(default)


def games_played(player):
    return int(_num(getattr(player, "stats", None), "games_played")
               or _num(player, "games_played"))


def _ice_time(player, team_games):
    from manager_career import STATUS_EXPECTED_SHARE
    status = getattr(player, "squad_status", None) or "Rotation"
    if team_games < 10 or getattr(player, "is_injured", False):
        return None
    gp = games_played(player)
    short = STATUS_EXPECTED_SHARE.get(status, 0.4) - gp / team_games
    who = _STATUS.get(status, str(status).lower())
    if short > 0.10:
        return (-60 if short > 0.25 else -30,
                f"Wants to play more: {gp} of {team_games} games, "
                f"and he sees himself as {who}")
    return None


def _results(team):
    last = list(getattr(team, "recent_results", None) or [])[-10:]
    if len(last) < 5:
        return None
    share = sum({"W": 2, "OTL": 1}.get(r, 0) for r in last) / (2 * len(last))
    wins = last.count("W")
    if share >= 0.65:
        return 8, f"Winning: {wins} of the last {len(last)}"
    if share <= 0.35:
        return -12, f"Losing wears on him: {wins} wins in {len(last)}"
    return None


def reasons(player, team, team_games, response=None):
    """[(weight, text)], the strongest first. Below zero is a complaint."""
    out = []
    if getattr(player, "transfer_requested", False):
        out.append((-100, "Has asked to leave"))
    try:
        fallouts = importlib.import_module("fallouts")
        stage = fallouts.stage_of(player, team)
        if stage is not None and stage < fallouts.REQUEST:
            out.append((-35 - 15 * stage, fallouts.words(player, team)))
    except Exception:
        pass
    if getattr(player, "promise_made", ""):
        out.append((-40, "Waiting for the ice time you promised"))
    out.append(_ice_time(player, team_games))
    label = (response or {}).get("label")
    out.append({"Quit on coach": (-70, "Has quit on the coach"),
                "Tuning out": (-45, "Has stopped listening to the coach"),
                "Bought in": (20, "Believes in the coach")}.get(label))
    try:
        from manager_career import market_happiness_delta
        delta, why = market_happiness_delta(player, team)
        if delta and why:
            first = why.split("; ")[0]
            bad = first in ("far from home",) or "fishbowl" in first
            out.append(((-10 if bad else 10) * abs(delta) // 2,
                        first[:1].upper() + first[1:]))
    except Exception:
        pass
    try:
        settled = importlib.import_module("dressing_room").integration_of(
            team, player)
        if settled is not None and float(settled) < 50:
            out.append((-20, "Still finding his place in the room"))
    except Exception:
        pass
    out.append(_results(team))
    return sorted((r for r in out if r and r[0]), key=lambda r: -abs(r[0]))


def needs_you(player, why):
    """A man to do something about: low, or with a real complaint."""
    return (_num(player, "morale", 70) <= LOW_MOOD
            or _num(player, "happiness", 70) <= LOW_MOOD
            or any(w <= -40 for w, _t in why))


def mind_line(player, why):
    """One line for the table: his complaint if he has one, else what is
    going well for him."""
    if not why:
        return "Nothing pressing"
    bad = [t for w, t in why if w < 0]
    if bad and (needs_you(player, why) or why[0][0] < 0):
        return bad[0]
    return why[0][1]
