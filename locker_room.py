# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""What a man says after the game, and it is always about this game.

Chris, 2027-01-02: answers in the room have to be real. Rumours can float
around; a quote can't. Before this a player could enjoy "the two points"
after a loss, or praise a power play that never scored. Here the facts of
the night are read from the engine's own goals and totals, every quote
with a claim in it is checked against them, and the big moments (an
overtime winner, a comeback, a hat trick, a shutout) are what he talks
about. Words about another man can start something, or keep it going.
"""
import re


def _id(value):
    return str(getattr(value, "id", value) or "")


def read(log, team_stats, home, away, scores, went_ot) -> dict:
    """The night, as far as the engine wrote it down."""
    goals = []
    for event in log or ():
        if not isinstance(event, dict) or str(
                event.get("type", "")).lower() != "goal":
            continue
        more = event.get("details") if isinstance(
            event.get("details"), dict) else {}
        who = _id(more.get("scorer_id") or event.get("scorer_id")
                  or event.get("scorer") or event.get("player")
                  or event.get("shooter"))
        h, a = (int(event.get(k, 0) or 0)
                for k in ("home_score", "away_score"))
        before = goals[-1]["score"] if goals else (0, 0)
        if (h, a) == before:
            continue
        at = event.get("timestamp", event.get("elapsed", event.get("t")))
        goals.append({
            "who": who, "home": h > before[0], "score": (h, a),
            "period": int(event.get("period", 1) or 1),
            "at": float(at or 0.0), "strength": str(event.get(
                "strength") or more.get("strength") or "ev").lower()})
    hs, aws = (int(x or 0) for x in (scores or (0, 0))[:2])
    # A shootout winner is in the score and not in the goals.
    whole = bool(goals) and 0 <= (hs + aws) - len(goals) <= int(
        bool(went_ot)) or hs + aws == 0
    return {"goals": goals, "whole": whole, "scores": (hs, aws),
            "ot": bool(went_ot), "stats": team_stats or {},
            "home": home, "away": away}


def side(night, team) -> dict:
    """The same night from one room."""
    at_home = team is night["home"]
    mine, theirs = night["scores"] if at_home else night["scores"][::-1]
    opp = night["away"] if at_home else night["home"]
    out = {"won": mine > theirs, "home": at_home, "mine": mine,
           "theirs": theirs, "gap": abs(mine - theirs), "ot": night["ot"],
           "opp": opp, "known": night["whole"], "scorers": {},
           "down": 0, "up": 0, "winner": None, "late": False}
    need = theirs + 1
    count = 0
    for goal in night["goals"]:
        h, a = goal["score"] if at_home else goal["score"][::-1]
        out["down"] = max(out["down"], a - h)
        out["up"] = max(out["up"], h - a)
        if goal["home"] == at_home:
            count += 1
            out["scorers"][goal["who"]] = out["scorers"].get(
                goal["who"], 0) + 1
            if out["won"] and count == need:
                out["winner"] = goal["who"]
                out["sudden"] = goal["period"] >= 4
                out["late"] = goal["period"] == 3 and goal["at"] >= 3300.0
    stats = night["stats"]
    my = stats.get(getattr(team, "team_name", "")) or {}
    his = stats.get(getattr(opp, "team_name", "")) or {}

    def pick(row, *names):
        for name in names:
            if row.get(name) is not None:
                return int(row[name])
        return None
    out["pp"] = pick(my, "power_play_goals")
    out["pp_tries"] = pick(my, "power_play_opportunities")
    out["pk_allowed"] = pick(his, "power_play_goals")
    out["pk_tries"] = pick(his, "power_play_opportunities")
    return out


# --- does a stock line hold tonight? ----------------------------------------

_CLAIMS = (
    (r"power play cashed|special teams were sharp|special teams are huge",
     lambda f: bool(f["pp"]) and f["pk_allowed"] == 0),
    (r"penalty kill gave|penalty kill was outstanding",
     lambda f: f["pk_allowed"] == 0 and (f["pk_tries"] or 0) >= 2),
    (r"power play is clicking", lambda f: bool(f["pp"])),
    (r"power play has gone quiet",
     lambda f: f["pp"] == 0 and (f["pp_tries"] or 0) >= 2),
    (r"penalty kill is bleeding", lambda f: (f["pk_allowed"] or 0) >= 2),
    (r"stayed out of the box",
     lambda f: f["pk_tries"] is not None and f["pk_tries"] <= 2),
    (r"win on the road", lambda f: not f["home"]),
    (r"the fans were|front of this crowd|reward the fans|loud out there",
     lambda f: f["home"]),
    (r"tight one|close games", lambda f: f["gap"] <= 1),
    (r"defended a lead", lambda f: f["won"] and f["down"] == 0
     and f["known"]),
    (r"got the saves|goaltender was there|play of your goaltender",
     lambda f: f["theirs"] <= 2),
    (r"left out to dry", lambda f: f["theirs"] >= 5),
    (r"depth showed|every line|depth scoring|everybody contributed",
     lambda f: f["known"] and len(f["scorers"]) >= 4),
    (r"clean all night|all over the ice|choked them off|all night",
     lambda f: f["won"] and f["gap"] >= 2),
    (r"sixty[- ]minute", lambda f: not f["ot"]),
    (r"five-on-five play has dried", lambda f: f["mine"] - (
        f["pp"] or 0) <= 1),
    # Nobody has checked these, so nobody says them.
    (r"parents were here|empty seats|shuffling the lines|"
     r"captain has been quiet|teams below you|back-to-back games|"
     r"I saw the puck", lambda f: False),
)


def holds(text, facts) -> bool:
    """False when the line claims something that didn't happen."""
    for pattern, true in _CLAIMS:
        if re.search(pattern, text, re.I):
            try:
                if not true(facts):
                    return False
            except Exception:
                return False
    return True


#: After a loss. The old bank only knew how to win.
LOSS = {
    "great": [
        "“That's on us. We know what we have to fix, and we start tomorrow.”",
        "“They were better tonight. I won't dress it up.”",
        "“You learn more from this one than from a win. We'd better.”",
        "“Nobody in here is happy, and nobody is pointing fingers.”",
        "“We'll look at it in the morning and own it.”",
    ],
    "bland": [
        "“Not our night. We'll move on to the next one.”",
        "“Credit to them. We have to be better.”",
        "“It's a long season. You can't get too low.”",
        "“We didn't get the result. That's hockey.”",
        "“We'll watch the tape and go from there.”",
        "“One game at a time. We'll be ready for the next one.”",
    ],
    "awkward": [
        "“Uh... yeah. We lost. It's not great.”",
        "“I don't really have an answer for that. Sorry.”",
        "“Um, I don't know. It just didn't go our way.”",
        "“Can I, uh... can I go?”",
    ],
}


def stock(bank, outcome, facts, rng) -> str:
    """A line he can say tonight without lying."""
    if not facts["won"]:
        return rng.choice(LOSS[outcome])
    return rng.choice([q for q in bank[outcome] if holds(q, facts)]
                      or ["“We'll take it. On to the next one.”"])


# --- the big moments --------------------------------------------------------

def _word(n):
    return {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}.get(
        n, str(n))


def moments(player, facts, team) -> list:
    """[(weight, quote)]: what really happened that he would talk about."""
    if not facts["known"]:
        return []
    me, out = _id(player), []
    opp = getattr(facts["opp"], "city", "") or getattr(
        facts["opp"], "team_name", "them")
    names = {_id(p): getattr(p, "last_name", "") or p.full_name
             for p in getattr(team, "roster", None) or ()}
    mine = facts["scorers"].get(me, 0)
    goalie = "GOAL" in str(getattr(
        player, "primary_position", "")).upper()
    winner = facts["winner"]
    if facts["won"]:
        if winner == me and facts.get("sudden"):
            out.append((9, "“I saw a bit of net and let it go. Overtime "
                           "winners, you never get tired of those.”"))
        elif winner == me and facts["late"]:
            out.append((7, "“Late in a game like that you just want it on "
                           "your stick. I'm glad it was on mine.”"))
        elif winner == me:
            out.append((4, "“I'll take the winner, but the guys did the "
                           "work on it.”"))
        elif winner in names and facts.get("sudden"):
            out.append((5, f"“{names[winner]} in overtime, who else? The "
                           "whole bench was over the boards.”"))
        elif winner in names and facts["late"]:
            out.append((4, f"“{names[winner]} stepped up when we needed "
                           "one late. That's what he does.”"))
        if facts["down"] >= 2:
            out.append((7, f"“Down {_word(facts['down'])}, nobody on the "
                           "bench said a word about it. We just kept "
                           "coming.”"))
        if facts["theirs"] == 0:
            out.append((8, "“The guys made it easy on me. A shutout is "
                           "everybody's.”") if goalie else
                       (5, "“Our goalie was the best player out there. "
                           f"{opp} had nothing to show for it.”"))
    else:
        if facts["up"] >= 2:
            out.append((8, f"“We were up {_word(facts['up'])}. You can't "
                           "give that one away. That's on all of us.”"))
        if facts["ot"]:
            out.append((4, "“We got a point and we wanted two. Overtime "
                           "can go either way.”"))
        if facts["mine"] == 0:
            out.append((6, "“You don't win when you don't score. Their "
                           "goalie was good and we made it easy for him.”"))
        if facts["theirs"] >= 6:
            out.append((5, f"“{_word(facts['theirs']).capitalize()} "
                           "against. That's embarrassing, and we know it.”"))
    if mine >= 3:
        out.append((9, "“They were going in tonight. You don't get many "
                       "of those, so I'll keep the puck.”" if facts["won"]
                    else f"“I'd trade all {_word(mine)} for the win.”"))
    elif mine == 2:
        out.append((3, "“Two of them went in for me. My linemates found "
                       "me all night.”" if facts["won"] else
                    "“Two goals don't mean much when you lose.”"))
    hat = next((w for w, n in facts["scorers"].items()
                if n >= 3 and w != me and w in names), None)
    if hat:
        out.append((6, f"“{names[hat]} had {_word(facts['scorers'][hat])} "
                       "tonight. You just try to get him the puck.”"))
    if facts["won"] and (facts["pp"] or 0) >= 2:
        out.append((4, f"“{_word(facts['pp']).capitalize()} on the power "
                       "play. That was the game.”"))
    if not facts["won"] and (facts["pk_allowed"] or 0) >= 2:
        out.append((4, f"“We gave them {_word(facts['pk_allowed'])} on "
                       "the power play. You can't do that.”"))
    return out


def hero(team, facts):
    """Whoever the reporters want: the man of the moment."""
    if not facts["known"]:
        return None
    wanted = None
    if facts["won"] and facts["winner"] and (
            facts.get("sudden") or facts["late"]):
        wanted = facts["winner"]
    elif facts["scorers"]:
        best = max(facts["scorers"], key=facts["scorers"].get)
        wanted = best if facts["scorers"][best] >= 2 else None
    return next((p for p in team.roster if _id(p) == wanted), None)


# --- words that start something ---------------------------------------------

def sore_point(player, team, opp, rivalries, today):
    """(kind, other man or None, what it is about) when there is really
    something between them: tonight, or from before."""
    import physicality as _ph
    day = str(today)[:10] if today else None
    feud = _ph._club_feud(rivalries, team, opp) or {}
    for inc in reversed(feud.get("incidents") or ()):
        if day and str(inc.get("date", ""))[:10] != day:
            break
        who = next((p for p in opp.roster
                    if p.full_name in str(inc.get("detail", ""))), None)
        kind = inc.get("kind")
        if who is None:
            continue
        if kind in ("taunt", "celebration") and str(
                inc["detail"]).startswith(who.full_name):
            return "taunt", who
        if kind in ("star_injured", "player_injured", "controversial_hit") \
                and str(inc["detail"]).startswith(who.full_name):
            return "hit", who
    me = ("player", _id(player))
    there = {("player", _id(p)): p for p in opp.roster}
    worst = None
    for r in rivalries or ():
        if r.get("kind") != "player_player" or r.get("intensity", 0) < 25:
            continue
        pair = [tuple(map(str, r["a"])), tuple(map(str, r["b"]))]
        if me in pair:
            other = there.get(pair[1] if pair[0] == me else pair[0])
            if other is not None and (
                    worst is None or r["intensity"] > worst[1]):
                worst = (other, r["intensity"])
    return ("history", worst[0]) if worst else None


_WORDS = {
    "taunt": ("“{name} wants to celebrate like that? Fine. We'll see him "
              "again.”", "“Act like you've been there before. {name} "
              "will hear about that one.”"),
    "hit": ("“That hit was garbage. {name} knows it and the league should "
            "know it.”", "“You don't do that to one of our guys. {name} "
            "can answer for it next time.”"),
    "history": ("“{name} talks a lot for a guy who never has to back it "
                "up.”", "“Ask {name}. He's the one with all the "
                "answers.”"),
}
_CALM = {
    "taunt": "“He can celebrate how he likes. We'll worry about us.”",
    "hit": "“I'll leave that one to the league.”",
    "history": "“There's nothing there. We're both trying to win.”",
}


def words_about(player, team, opp, rivalries, today, rng):
    """He is asked about it. Returns {"quote", "about", "fired"} or None.
    A calm man lets it lie. A hot or cocky one doesn't, and both clubs
    will remember what he said."""
    point = sore_point(player, team, opp, rivalries, today)
    if point is None or point[1] is None:
        return None
    from bad_blood import hot_head, pest
    kind, other = point
    name = getattr(other, "last_name", "") or other.full_name
    if rng.random() >= min(.85, .55 * hot_head(player)
                           + .5 * pest(player)):
        return {"quote": _CALM[kind], "about": other, "fired": False}
    quote = rng.choice(_WORDS[kind]).format(name=name)
    from reputation_system import (add_rivalry, feed_grudge,
                                   record_game_incident, rivalry_between)
    record_game_incident(
        rivalries, team, opp, "player_comments",
        f"{player.full_name} went after {other.full_name} in the press")
    feed_grudge(rivalries, team, opp, grudge=1)
    old = rivalry_between(rivalries, player, other, "player_player")
    heat = int(old["intensity"]) if old else 15
    add_rivalry(rivalries, player, other, "player_player",
                min(75, heat + 8), "heavy_hits",
                f"{player.full_name} called out {other.full_name}.")
    return {"quote": quote, "about": other, "fired": True}
