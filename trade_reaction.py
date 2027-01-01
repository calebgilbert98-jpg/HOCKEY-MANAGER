# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""How a club's fans, room and board take a trade (board PD-52).

Value alone used to decide it. The same trade now reads differently by
who left, what the club is trying to do, and how much credit the GM has.
Fans and board are judged separately and each gives its reasons.

read_trade() must run BEFORE the assets move: captaincy, tenure and fan
love all belong to the old sweater. The result is kept on the trade's
decision-journal entry, which is already saved, and review_trades()
judges the deal again after its first season.

Scale: points of fan sentiment or board confidence, both 0-100.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, List

#: A side this unhappy counts as upset with the trade.
UPSET = -3.0
FAN_LIMIT = 12.0
BOARD_LIMIT = 9.0
#: A trade is reviewed once its first season is mostly played.
REVIEW_AFTER_DAYS = 150
#: Production gap (points plus a quarter per game) people remember.
REVIEW_MIN_GAP = 20.0
VETERAN_AGE = 29
#: Value gap that counts in full: about a first-round pick.
FULL_STAKE = 850.0
YOUNG_AGE = 23


def _is_pick(asset) -> bool:
    from game_classes import DraftPick
    return isinstance(asset, DraftPick)


def _club_goal(team, board) -> str:
    """'contend' | 'playoffs' | 'rebuild': what this club is trying to do."""
    expectation = getattr(board, "expectation", None)
    if expectation in ("win_cup", "contend"):
        return "contend"
    if expectation == "rebuild":
        return "rebuild"
    from deployment_policy import _team_direction
    direction = _team_direction(team)
    if expectation is None and direction == "buyer":
        return "contend"
    games = team.wins + team.losses + (getattr(team, "ot_losses", 0) or 0)
    sunk = games >= 30 and team.wins / games < 0.38
    return "rebuild" if direction == "seller" or sunk else "playoffs"


def _asked_out(player) -> bool:
    from player_decision import wants_out
    return bool(getattr(player, "transfer_requested", False)
                or wants_out(player))


def _expiring(player) -> bool:
    from salary_cap_system import has_pending_extension
    contract = getattr(player, "contract", None)
    return (contract is not None
            and int(getattr(contract, "years_remaining", 0) or 0) <= 1
            and not has_pending_extension(player))


def _value_points(ratio: float, stake: float) -> float:
    """0 for a fair deal; losing 1.5 to 1 on a deal that matters is -6.

    Most deals between depth players look lopsided as a ratio, and
    nobody minds. ``stake`` is the gap in trade value."""
    if ratio <= 0 or 0.90 <= ratio <= 1.10:
        return 0.0
    points = 6.0 * math.log(ratio) / math.log(1.5)
    if points > 0:
        points *= 0.5  # winning a deal pleases less than losing one hurts
    return max(-9.0, min(4.5, points)) * min(1.0, stake / FULL_STAKE)


def recent_trade_record(league, team_name: str, today: str) -> float:
    """Sum of fan and board verdicts on this club's trades in the last
    year, later reviews included. Negative means a run of bad deals."""
    from decision_journal import journal_list
    total = 0.0
    for entry in journal_list(league):
        if entry.get("kind") != "trade" or not entry.get("date"):
            continue
        if (date.fromisoformat(today)
                - date.fromisoformat(entry["date"])).days > 365:
            continue
        seen = (entry.get("context") or {}).get("reactions", {})
        mine = seen.get(team_name)
        if mine:
            total += mine["fans"] + mine["board"] + mine.get("review", 0.0)
    return total


def _patience(team, league, today: str):
    """(multiplier on bad news, reason or None)."""
    from reputation_system import gm_stature
    mult = 1.0 + (50 - gm_stature(team)) / 100.0
    record = recent_trade_record(league, team.team_name, today)
    mult -= max(-0.3, min(0.3, record / 60.0))
    mult = max(0.6, min(1.5, mult))
    if mult <= 0.8:
        return mult, "The GM's record earns him some patience"
    if mult >= 1.2:
        return mult, "The GM has used up his credit"
    return mult, None


def read_trade(team, gave: List[Any], got: List[Any], received: float,
               given: float, league, today: str,
               board=None) -> Dict[str, Any]:
    """One club's reaction to getting ``received`` in trade value for
    ``given``."""
    import reputation_system as rs
    from dressing_room import influence_of
    goal = _club_goal(team, board)
    ratio = received / max(1.0, given)
    value = _value_points(ratio, abs(received - given))
    out = [a for a in gave if not _is_pick(a)]
    arrived = [a for a in got if not _is_pick(a)]
    picks_out = len(gave) - len(out)
    star_in = [p for p in arrived if rs.is_star_player(p)]
    star_out = [p for p in out if rs.is_star_player(p)]
    future_in = (len(got) > len(arrived)
                 or any(p.age <= YOUNG_AGE for p in arrived))
    vets_out = [p for p in out if p.age >= VETERAN_AGE]
    selling = goal == "rebuild" and future_in and bool(vets_out)
    fans = [(value, "Value of the deal")]
    office = [(value * 0.7, "Value of the deal")]
    room = 0.0

    for p in out:
        name = p.full_name
        love = rs.fan_favourite_score(
            p, team, rivalries=rs._rivalry_store(league))["score"]
        loss = 0.0
        if love >= 85:
            loss = -9.0
        elif love >= 70:
            loss = -5.0
        elif love >= 55:
            loss = -1.5
        elif love < 20 and (getattr(p, "controversy", 0) or 0) >= 70:
            fans.append((2.0, f"Few will miss {name}"))
        if loss:
            why = ("The fans loved him: " if love >= 70
                   else "A popular player leaves: ") + name
            if _asked_out(p):
                loss, why = loss * 0.4, f"{name} wanted out"
            elif _expiring(p) and goal != "contend":
                loss *= 0.6
                why = f"{name}'s contract was running out"
            fans.append((loss, why))
        letter = getattr(p, "captaincy", None) in ("C", "A")
        if not _asked_out(p) and (letter or influence_of(p) >= 60):
            room -= 4.0 if p.captaincy == "C" else 2.0

    for p in star_in:
        fans.append((4.0, f"{p.full_name} is a star"))
        office.append((3.0, f"{p.full_name} is a star"))
    # How much worse is the team tonight? Picks and value do not help.
    if out:
        best_in = max((p.overall_rating() for p in arrived), default=60.0)
        drop = max(p.overall_rating() for p in out) - max(60.0, best_in)
        if drop >= 4.0:
            pain = min(8.0, drop * 0.5)
            if selling:
                pain *= 0.4
            why = "The team is weaker today"
            fans.append((-pain, why))
            if goal != "rebuild":
                office.append((-pain * 0.8, why))
    if star_out and not star_in:
        if selling or all(_asked_out(p) for p in star_out):
            office.append((-1.5, "A star leaves, for a reason"))
        else:
            office.append((-7.0 if goal == "contend" else -5.0,
                           "A star leaves with no star coming back"))

    if selling:
        fans.append((2.0, "Selling a veteran fits the rebuild"))
        office.append((3.0, "Selling a veteran fits the rebuild"))
    elif goal == "rebuild" and picks_out and any(
            p.age >= VETERAN_AGE for p in arrived):
        fans.append((-2.0, "A rebuilding club gave up its future"))
        office.append((-4.0, "A rebuilding club gave up its future"))
    elif goal == "contend" and vets_out and future_in and not arrived:
        fans.append((-2.0, "A contender sold instead of adding"))
        office.append((-3.0, "A contender sold instead of adding"))
    elif goal == "contend" and picks_out and star_in:
        office.append((2.0, "Futures spent on winning now"))

    def salary(players):
        return sum(int(getattr(p, "salary", 0) or 0) for p in players)
    from salary_cap_system import cap_space
    if cap_space(team) < 1_000_000 and \
            salary(out) - salary(arrived) >= 1_000_000:
        office.append((2.0, "It eased the cap"))

    patience, credit = _patience(team, league, today)

    def total(parts, limit):
        points = sum(v for v, _ in parts)
        if points < 0:
            points *= patience
        parts.sort(key=lambda t: -abs(t[0]))
        why = [r for v, r in parts if abs(v) >= 1.0][:3]
        if points < 0 and credit:
            why.append(credit)
        return round(max(-limit, min(limit, points)), 1), why

    fan_total, fan_why = total(fans, FAN_LIMIT)
    board_total, board_why = total(office, BOARD_LIMIT)
    return {"fans": fan_total, "fan_reasons": fan_why,
            "board": board_total, "board_reasons": board_why,
            "room": room, "goal": goal, "ratio": round(ratio, 3)}


def is_upset(reaction: Dict[str, Any]) -> bool:
    return (reaction["fans"] <= UPSET or reaction["board"] <= UPSET
            or reaction["room"] <= UPSET)


def _move(team, fans: float, office: float, today: str, why: str,
          board=None) -> None:
    from fan_sentiment import nudge_fan_sentiment
    if fans:
        nudge_fan_sentiment(team, fans, why, today)
    if board is not None:
        board.record_trade(office)
    elif not getattr(team, "is_user_team", False):
        # The user's confidence lives on his career board.
        team.board_confidence = max(0.0, min(
            100.0, float(team.board_confidence) + office))


def _mood(value: float) -> str:
    if value <= -6:
        return "furious"
    if value <= UPSET:
        return "upset"
    if value < 0:
        return "a little disappointed"
    if value == 0:
        return "not moved either way"
    return "delighted" if value >= 6 else "pleased"


def _tell_user(team, subject: str, text: str) -> None:
    from game_classes import EmailMessage, is_human_managed
    from reputation_system import _now
    if is_human_managed(team):
        team.inbox.add_message(EmailMessage(
            sender="Media Relations", sender_type="Staff", subject=subject,
            content=text, date_sent=_now(), is_important=False,
            category="League", priority=2))


def apply_reaction(team, other_name: str, reaction: Dict[str, Any],
                   today: str, board=None) -> None:
    """Move sentiment and confidence, and tell the user why."""
    _move(team, reaction["fans"], reaction["board"], today,
          f"trade with {other_name}", board)

    def line(who, key):
        why = reaction[key + "_reasons" if key == "board"
                       else "fan_reasons"]
        text = f"{who} {_mood(reaction[key])}."
        return text + ("\n" + "\n".join(f"• {r}" for r in why)
                       if why and reaction[key] else "")
    _tell_user(team, f"How the {other_name} trade went over",
               line("The fans are", "fans") + "\n\n"
               + line("The board is", "board"))


def review_trades(league, today: str, boards=None) -> int:
    """After a trade's first season: was it what it looked like?

    Runs in the offseason while the season's stats are still in place.
    Returns how many trades were reviewed. ``boards`` maps a club name to
    its career board."""
    import decision_journal as dj
    import reputation_system as rs
    boards = boards or {}
    teams = {t.team_name: t for t in rs._league_teams(league)}
    index = dj.player_index(league)
    done = 0
    for entry in dj.journal_list(league):
        ctx = entry.get("context") or {}
        reactions = ctx.get("reactions")
        if entry.get("kind") != "trade" or not reactions \
                or ctx.get("reviewed"):
            continue
        if (date.fromisoformat(today)
                - date.fromisoformat(entry["date"])).days < REVIEW_AFTER_DAYS:
            continue
        ctx["reviewed"] = today
        done += 1
        audit = dj.audit_entry(entry, league, _index=index)
        points = {"WIN": 1, "LOSS": -1}.get(audit["grade"], 0)
        a, b = teams.get(entry["team"]), teams.get(entry["other_team"])
        gap = abs(audit["in_score"] - audit["out_score"])
        if not points or gap < REVIEW_MIN_GAP or a is None or b is None:
            continue
        winner, loser = (a, b) if points > 0 else (b, a)
        for team, sign, other in ((winner, 1, loser), (loser, -1, winner)):
            seen = reactions.get(team.team_name)
            if not seen:
                continue
            # A verdict people did not see coming moves them more.
            swing = 5.0 if seen["fans"] * sign < 0 else 3.0
            seen["review"] = sign * swing
            _move(team, sign * swing, sign * swing * 0.6, today,
                  f"looking back at the {other.team_name} trade",
                  boards.get(team.team_name))
            _tell_user(
                team, f"One season on: the {other.team_name} trade",
                ("It worked out. " if sign > 0 else "It has not worked. ")
                + f"{audit['verdict']}\n\nThe fans and the board have "
                + ("warmed to it." if sign > 0 else "cooled on it."))
        if reactions[winner.team_name]["ratio"] <= 0.75:
            # The GM who looked robbed came out ahead: no hard feelings.
            rs.record_gm_dealing(league, winner, loser, 4, "aged_well")
        elif not is_upset(reactions[loser.team_name]):
            # Now it is a fleece, not a guess. A club that was upset on
            # the day already holds it against him.
            rs.record_fleece(league, winner, loser)
    return done
