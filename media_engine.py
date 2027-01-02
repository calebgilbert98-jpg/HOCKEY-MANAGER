# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
# media_engine.py — the press as a living ecosystem.
#
# Real NHL markets behave differently. Toronto is a fishbowl, Montreal is a
# pressure cooker, Edmonton has its Jim Matheson types, and half the league
# barely gets asked about the power play. This engine models that:
#
#   * 32 market profiles: intensity / adversarialness / loyalty / patience.
#   * Reporters per market: a mix of stirrers, loyalists and neutrals, each
#     with credibility and fan approval that move with events.
#   * Post-game interviews, Hockey Night in Canada style: a different player
#     every night. Some guys are naturals on camera; some are not.
#   * Ongoing narratives (hot seat, leadership questions, goalie
#     controversy, trade chatter) that persist across days, get poked at by
#     stirrers, get shut down by composed players -- and mostly fizzle out.
#   * Rare, realistic discipline: hot-headed players popping off after a
#     heated loss get fined; Tortorella types who stonewall the press get
#     fined; coach-vs-reporter arguments can escalate into real beefs.
#
# Design constraints (per direction): ongoing stories, nothing ridiculous.
# Drama is rare by construction, effects are small (morale +/-1, chemistry
# -2, controversy +3), fines are realistic, and the whole thing costs a few
# attribute reads per game -- it never slows the sim and never blows up
# teams. Everything degrades gracefully on partial data.

from __future__ import annotations

import random
import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from nhl_teams import for_club, same_club


# ---------------------------------------------------------------------------
# Market profiles: intensity, adversarial, loyalty, patience (0-100)
# ---------------------------------------------------------------------------
# intensity:    how much coverage -- is there even a scrum?
# adversarial:  how hostile the questions get when things go bad
# loyalty:      do the local press defend the team or pile on
# patience:     how long a skid runs before the heat arrives (high = patient)

MARKET_PROFILES: Dict[str, Tuple[int, int, int, int]] = {
    # Atlantic
    "Boston Bruins": (80, 60, 55, 50),
    "Buffalo Sabres": (60, 50, 60, 55),
    "Detroit Red Wings": (68, 50, 60, 60),
    "Florida Panthers": (58, 42, 68, 68),
    "Montréal Canadiens": (92, 70, 35, 30),
    "Ottawa Senators": (70, 60, 50, 50),
    "Tampa Bay Lightning": (60, 40, 70, 70),
    "Toronto Maple Leafs": (95, 75, 30, 25),
    # Metropolitan
    "Carolina Hurricanes": (55, 40, 70, 70),
    "Columbus Blue Jackets": (55, 45, 65, 65),
    "New Jersey Devils": (62, 52, 58, 58),
    "New York Islanders": (60, 55, 60, 60),
    "New York Rangers": (85, 65, 40, 40),
    "Philadelphia Flyers": (82, 70, 45, 40),
    "Pittsburgh Penguins": (72, 55, 60, 55),
    "Washington Capitals": (65, 50, 60, 60),
    # Central
    "Chicago Blackhawks": (70, 55, 55, 55),
    "Colorado Avalanche": (62, 45, 65, 65),
    "Dallas Stars": (58, 42, 68, 68),
    "Minnesota Wild": (60, 45, 68, 65),
    "Nashville Predators": (55, 40, 72, 70),
    "St. Louis Blues": (60, 48, 65, 62),
    "Utah Hockey Club": (45, 35, 75, 75),
    "Winnipeg Jets": (65, 50, 65, 55),
    # Pacific
    "Anaheim Ducks": (50, 40, 70, 72),
    "Calgary Flames": (70, 60, 55, 50),
    "Edmonton Oilers": (78, 65, 55, 45),
    "Los Angeles Kings": (62, 48, 62, 62),
    "San Jose Sharks": (52, 42, 68, 70),
    "Seattle Kraken": (55, 40, 70, 72),
    "Vancouver Canucks": (75, 60, 50, 45),
    "Vegas Golden Knights": (66, 55, 55, 50),
}

_DEFAULT_MARKET = (55, 45, 65, 65)


def market_of(team_name: str) -> Dict[str, int]:
    prof = for_club(MARKET_PROFILES, team_name, _DEFAULT_MARKET)
    return {"intensity": prof[0], "adversarial": prof[1],
            "loyalty": prof[2], "patience": prof[3]}


# ---------------------------------------------------------------------------
# Reporters
# ---------------------------------------------------------------------------

_REPORTER_FIRST = [
    "Jim", "Mike", "Dave", "Steve", "Paul", "Mark", "Chris", "Dan",
    "Sarah", "Jen", "Katie", "Laura", "Megan", "Erin", "Alex", "Sam",
    "Tony", "Rob", "Kevin", "Brian", "Scott", "Jeff", "Andy", "Nick",
]
_REPORTER_LAST = [
    "Matheson", "Thompson", "Reynolds", "Callahan", "Brennan", "Foster",
    "Gallagher", "Hughes", "Kowalski", "Lindgren", "Marsh", "Nolan",
    "O'Brien", "Petrov", "Quinn", "Rossi", "Sutter", "Tremblay",
    "Vance", "Whitaker", "Yamamoto", "Zajac", "Bishop", "Crane",
]

# archetype -> question-tone bias
_ARCHETYPES = ("stirrer", "loyalist", "neutral")


class Reporter:
    """One media personality on a beat. Pickle-friendly plain class."""

    def __init__(self, name: str, market: str, archetype: str):
        self.id = f"{market}|{name}"
        self.name = name
        self.market = market
        self.archetype = archetype  # stirrer | loyalist | neutral
        self.credibility = 60.0     # 0-100; dings when narratives collapse
        self.fan_approval = 50.0    # 0-100; fans love loyalists, hate wrong stirrers

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Reporter {self.name} ({self.archetype})>"


class Narrative:
    """An ongoing media storyline. Heat decays daily; most die quietly."""

    def __init__(self, kind: str, team_name: str, title: str,
                 subjects: Optional[List[str]] = None, heat: float = 45.0):
        self.id = f"{kind}:{team_name}:{random.randrange(10**6)}"
        self.kind = kind  # hot_seat | leadership | goalie | trade_rumor |
                          # prospect_watch | trust_process | cup_window |
                          # legacy_chase | deadline_race (narrative ignition)
        self.team_name = team_name
        self.title = title
        self.subjects = list(subjects or [])
        self.heat = float(heat)  # 0-100

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Narrative {self.title} heat={self.heat:.0f}>"


class CoachMediaBeef:
    """An escalating coach-vs-reporter conflict."""

    def __init__(self, coach_name: str, reporter_id: str, reporter_name: str,
                 team_name: str):
        self.coach_name = coach_name
        self.reporter_id = reporter_id
        self.reporter_name = reporter_name
        self.team_name = team_name
        self.level = 1  # 1: testy exchange, 2: open hostility, 3: full circus
        self.days_quiet = 0


def ensure_media_state(league: Any) -> None:
    """Build reporters / narrative lists on first use. Idempotent."""
    if getattr(league, "reporters", None) is None:
        reporters: List[Reporter] = []
        for team_name in MARKET_PROFILES:
            seed = __import__('zlib').crc32(str(team_name).encode()) % (2 ** 32)
            rng = random.Random(seed)
            firsts = rng.sample(_REPORTER_FIRST, 3)
            lasts = rng.sample(_REPORTER_LAST, 3)
            for i, arch in enumerate(_ARCHETYPES):
                reporters.append(Reporter(
                    f"{firsts[i]} {lasts[i]}", team_name, arch))
        league.reporters = reporters
    for attr, default in (("media_narratives", []),
                          ("coach_media_beefs", []),
                          ("media_fines", []),
                          ("media_recent_faces", [])):
        if getattr(league, attr, None) is None:
            setattr(league, attr, default)


def reporters_for(market: str, league: Any) -> List[Reporter]:
    ensure_media_state(league)
    return [r for r in league.reporters if same_club(r.market, market)]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _f(player: Any, name: str, default: float = 50.0) -> float:
    try:
        v = getattr(player, name, default)
        return float(default if v is None else v)
    except (TypeError, ValueError):
        return float(default)


def _overall(player: Any) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        return 70.0


def _team_name(team: Any) -> str:
    return (getattr(team, "team_name", None)
            or getattr(team, "name", None) or "Unknown")


def _win_pct(team: Any) -> float:
    w = float(getattr(team, "wins", 0) or 0)
    l = float(getattr(team, "losses", 0) or 0)
    ot = float(getattr(team, "ot_losses", 0) or 0)
    return w / (w + l + ot) if (w + l + ot) > 0 else 0.5


def _games_played(team: Any) -> int:
    return int((getattr(team, "wins", 0) or 0)
               + (getattr(team, "losses", 0) or 0)
               + (getattr(team, "ot_losses", 0) or 0))


def _head_coach_of(team: Any) -> Optional[Any]:
    try:
        import reputation_system as _rs
        return _rs._head_coach_of(team)
    except Exception:
        return None


def _captain_of(team: Any) -> Optional[Any]:
    try:
        for p in (getattr(team, "roster", []) or []):
            if str(getattr(p, "captaincy", "") or "").upper() == "C":
                return p
    except Exception:
        pass
    return None


def media_savvy(player: Any) -> float:
    """0-100: how equipped is this guy for a camera in his face?

    Composure does the heavy lifting; low controversy helps (boring is
    safe); leadership and NHL miles round it out.
    """
    g = _f(player, "nhl_games_played", 0)
    savvy = (_f(player, "composure", 60) * 0.35
             + (100.0 - _f(player, "controversy", 30)) * 0.25
             + _f(player, "leadership", 50) * 0.15
             + min(g / 150.0, 1.0) * 15.0
             + _f(player, "pressure_player", 50) * 0.10)
    return max(0.0, min(100.0, savvy))


# ---------------------------------------------------------------------------
# Interview content
# ---------------------------------------------------------------------------

_QUOTES = {
    "great": [
        "“We stuck to our game for sixty minutes. When we play like that, we're a tough out.”",
        "“The fans were unbelievable tonight — we fed off that energy.”",
        "“It's about the two points. Nothing else matters right now.”",
        "“We've got a room that believes. That's all I'll say.”",
        "“When we manage the puck like that, good things happen. It was a full-team win.”",
        "“We played on top of them all night. That's the identity we're building here.”",
        "“Our forecheck did the work. We were heavy on pucks and it paid off.”",
        "“Between the pipes we got the saves when we needed them, and the boys took care of the rest.”",
        "“Special teams were sharp. In this league that's the difference more nights than not.”",
        "“We defended from the net out tonight. That's how you win on the road.”",
        "“Nobody cheated for offense. We stayed above the puck and we were rewarded.”",
        "“Our five-on-five game was strong. We won battles all over the ice.”",
        "“We talked about a sixty-minute effort before the game, and that's what we got.”",
        "“The back end moved the puck clean all night. That starts everything for us.”",
        "“We got pucks deep, went to work, and wore them down. Simple recipe.”",
        "“Our compete was there from the drop of the puck. We never let up.”",
        "“We played fast and we played connected. Five guys moving together.”",
        "“The penalty kill gave us momentum, and the power play cashed in. That's the game right there.”",
        "“We won our net-front battles at both ends. You do that, you usually like the result.”",
        "“We kept it simple, we finished checks, and we trusted each other. That's our hockey.”",
        "“Our depth showed tonight. Every line gave us something.”",
        "“We didn't give them anything easy. In this league you have to earn your ice.”",
        "“We played with pace and purpose. That's the team we want to be every night.”",
        "“The room was focused from the morning skate. We carried it into the game.”",
        "“We boxed out, we cleared pucks, and we let our goaltender see everything. Textbook.”",
        "“We stayed out of the box and played five-on-five. That's our best hockey.”",
        "“We capitalized on our chances and defended a lead the right way.”",
        "“Our neutral-zone forecheck choked them off. They had nowhere to go.”",
        "“We played heavy but we played smart. Disciplined hockey wins in this league.”",
        "“Everybody bought in. When the room is like that, we're hard to play against.”",
        "“We managed the game well — clock, puck, shifts. That's a mature win.”",
    ],
    "bland": [
        "“Yeah, you know, we just tried to play our game out there.”",
        "“It's a long season. We'll take the two points and move on.”",
        "“I thought we competed hard. That's what we're asking for.”",
        "“Yeah, I mean, you know, both teams played hard. We're happy with the two points.”",
        "“You know what, it is what it is. We just gotta keep playing our game.”",
        "“Obviously they're a good team over there. We just stuck with it.”",
        "“At the end of the day, it's a team game. Everybody contributed.”",
        "“We're just taking it one game at a time right now.”",
        "“You know, pucks go in, pucks don't go in. Tonight they went in.”",
        "“We just wanted to come out and establish our forecheck. I think we did that.”",
        "“Credit to the guys. We battled. That's all you can ask.”",
        "“It's a process. We're building something here and tonight was a step.”",
        "“Yeah, I mean, that's hockey. Sometimes you're on the right side of it.”",
        "“We got some bounces and we made some plays. That's usually how it goes.”",
        "“You know, we talked about starting on time and I thought we did that.”",
        "“Our goaltender was there when we needed him. That's his job and he did it.”",
        "“We're not looking too far ahead. Just the next shift, the next period.”",
        "“I think we played a pretty solid sixty minutes. Not perfect, but solid.”",
        "“The fans were great. We always appreciate the support.”",
        "“Yeah, you know, it's a long year. You take the points when you can get them.”",
        "“We just tried to keep our shifts short and play the right way.”",
        "“Obviously we wanted to be better in some areas, but we'll take it.”",
        "“It's a good group in here. We like where we're at.”",
        "“You know, special teams are huge. We were pretty good there tonight.”",
        "“We knew it was gonna be a tight one. Those are the fun ones to play in.”",
        "“I don't know, I just tried to get pucks to the net. That's my game.”",
        "“We've got great leadership in this room. That goes a long way.”",
        "“Yeah, it's nice to get rewarded. We've been working hard.”",
        "“We just focused on our details. The rest takes care of itself.”",
        "“At this level every game is tough. Nothing comes easy.”",
    ],
    "awkward": [
        "“Uh... yeah. I mean. We scored more than them, so. Yeah.”",
        "“I don't really know what to tell you. We won? That's good.”",
        "“Um... yeah. That was pretty cool. The guys were great.”",
        "“I just... I tried not to mess up. It worked out.”",
        "“Uh, I don't know. I just played. It was fun.”",
        "“Yeah. Uh. Good game. Good win. That's... yeah.”",
        "“I mean, the vets helped me out a lot. So, thanks to them.”",
        "“I was pretty nervous at the start. Then it was just hockey.”",
        "“Uh, I don't really have an answer for that. Sorry.”",
        "“Yeah, I saw the puck and I just... shot it. It went in.”",
        "“Um, my parents were here, so that was nice.”",
        "“I don't know what to say. It was awesome. That's it.”",
        "“Uh, the room's great. Everybody's been awesome to me.”",
        "“Yeah, I mean... no. I don't know. We played good.”",
        "“Sorry, what was the question? Uh. Yeah, good game.”",
        "“I just tried to keep it simple. Coach says that a lot.”",
        "“Um... it was loud out there. Really loud.”",
        "“I don't think it really hit me yet. Maybe later.”",
        "“Yeah, the guys were chirping me on the bench. It was funny.”",
        "“Uh, I'm just happy to be here. Honestly.”",
    ],
}

# ---------------------------------------------------------------------------
# R13: when-gates on the postmatch question banks.
#
# Every bank entry is {"q": <text>, "when": <gate or None>}. A gate is a
# predicate over the gate context built by _presser_gate_ctx() for the team
# being interviewed on this night. Gates are premise-restrictive: each one
# must exclude REAL cases (the acceptance probe counts exclusions across a
# season sim -- no trivially-true gates).
#
# Failure mode is closed: a gate that raises, or a premise that can't be
# read (no date, unreadable standings), EXCLUDES the question. Ungated
# questions are always eligible, so the pool can never drain to empty.
# ---------------------------------------------------------------------------

def _q(text, when=None):
    """One bank entry: question text plus an optional premise gate."""
    return {"q": text, "when": when}


def _presser_playoff_facts(league, team):
    """(gap, pts, cutoff): this team's points above (+) / below (-) the
    conference playoff cutoff, plus the raw numbers. (None, None, None)
    when the standings can't be read (fail closed).

    Cutoff = points of the 8th-place team in the team's conference pool
    (the NHL takes 8 per conference); pools smaller than 8 use the last
    team in the pool.
    """
    try:
        teams = [t for t in (getattr(league, "teams", None) or [])
                 if (getattr(t, "league_name", "") or "")
                 == "National Hockey League"]
        if len(teams) < 4:
            return None, None, None

        def _conf(t):
            c = getattr(t, "conference", "") or ""
            if c in ("Eastern", "Western"):
                return c
            div = getattr(t, "division", "") or ""
            if div in ("Atlantic", "Metropolitan"):
                return "Eastern"
            if div in ("Central", "Pacific"):
                return "Western"
            return "Eastern"

        mine = _conf(team)
        rows = []
        for t in teams:
            if _conf(t) != mine:
                continue
            w = int(getattr(t, "wins", 0) or 0)
            l = int(getattr(t, "losses", 0) or 0)
            otl = int(getattr(t, "ot_losses", 0) or 0)
            rows.append((2 * w + otl, _team_name(t)))
        if len(rows) < 4:
            return None, None, None
        rows.sort(key=lambda r: r[0], reverse=True)
        cutoff = rows[min(8, len(rows)) - 1][0]
        me = _team_name(team)
        mine_pts = next((p for p, n in rows if n == me), None)
        if mine_pts is None:
            return None, None, None
        return mine_pts - cutoff, mine_pts, cutoff
    except Exception:
        return None, None, None


def _presser_gate_ctx(league, team, won, game_date, tonight_recorded=True,
                      playoffs=False):
    """Snapshot the premises the R13 gates read. Never raises.

    Timing (two call paths -- the gates must be right on both):
    * User-game path: _process_single_game_result (which appends tonight to
      team.recent_results) runs BEFORE cover_game -> tonight_recorded=True.
    * Batch path (all AI-vs-AI games): cover_game runs BEFORE
      _record_game_result -> tonight_recorded=False. The W/L/OTL record IS
      fresh on both paths (standings update first); only the trail lags.
    """
    g = {"won": bool(won), "streak": 0, "days_to_deadline": None,
         "pts_off_cutoff": None, "pts": None, "cutoff_pts": None,
         "season_len": None, "gp": 0, "in_season": False,
         "playoffs": bool(playoffs)}
    w = l = otl = 0
    try:
        w = int(getattr(team, "wins", 0) or 0)
        l = int(getattr(team, "losses", 0) or 0)
        otl = int(getattr(team, "ot_losses", 0) or 0)
        g["gp"] = w + l + otl
        g["pts"] = 2 * w + otl
    except Exception:
        pass
    try:
        from daily_news import _streak_current_losing
        base = int(_streak_current_losing(team) or 0)
    except Exception:
        base = 0
    # A win tonight snaps any skid on either path. A loss tonight extends
    # the trail -- but on the batch path tonight isn't in the trail yet.
    streak = 0 if won else (base if tonight_recorded else base + 1)
    # Cross-season / corrupt-trail guards (mirror the R8e bucket):
    # reset_season_record never clears recent_results, so the trail can
    # hold last season's games -- the streak can never exceed this
    # season's games played, and the ledger must hold the skid.
    streak = min(streak, g["gp"])
    if streak > 0 and (l + otl) < streak:
        streak = 0
    g["streak"] = streak
    try:
        month = getattr(game_date, "month", 0) or 0
        if month in (10, 11, 12, 1, 2, 3, 4):
            g["in_season"] = True
            from trade_deadline_manager import trade_deadline_date
            dd = trade_deadline_date(league)
            if type(dd) is date:
                g["days_to_deadline"] = (dd - game_date).days
    except Exception:
        pass
    try:
        gap, pts, cutoff = _presser_playoff_facts(league, team)
        g["pts_off_cutoff"] = gap
        g["cutoff_pts"] = cutoff
        if pts is not None:
            g["pts"] = pts
    except Exception:
        pass
    try:
        n = getattr(league, "season_games_count", None)
        g["season_len"] = int(n) if n else None
    except Exception:
        pass
    return g


# --- R13 gate predicates (each takes the gate ctx; never raises) ---

def _g_home_loss_pattern(g):
    "Another loss at home becoming a pattern -- a home loss extending a skid."
    try:
        return (not g["won"]) and int(g["streak"] or 0) >= 2
    except Exception:
        return False


def _g_home_skid(g):
    "Fans booing at home -- only when the crowd has watched a real skid."
    try:
        return (not g["won"]) and int(g["streak"] or 0) >= 3
    except Exception:
        return False


def _g_fracture(g):
    "Is the room fracturing -- only on a genuine 3+ game slide."
    try:
        return int(g["streak"] or 0) >= 3
    except Exception:
        return False


def _g_losing_stretch(g):
    "A losing stretch -- only when the streak is really a stretch (4+)."
    try:
        return int(g["streak"] or 0) >= 4
    except Exception:
        return False


def _g_deep_skid(g):
    "Five straight losses -- the premise says five; require five."
    try:
        return int(g["streak"] or 0) >= 5
    except Exception:
        return False


def _g_deadline_window(g):
    "Trade-deadline premises -- only inside the two weeks before it."
    try:
        d = g["days_to_deadline"]
        return d is not None and 0 <= int(d) <= 14
    except Exception:
        return False


def _g_playoff_race(g):
    """Playoff-race premises -- late regular season (60+ GP), within 6 pts
    of the cut, and not mathematically eliminated. Never in the playoffs
    themselves: once you're in, there is no more "race"."""
    try:
        if g.get("playoffs"):
            return False
        p = g["pts_off_cutoff"]
        if not (bool(g["in_season"]) and int(g["gp"] or 0) >= 60
                and p is not None and abs(int(p)) <= 6):
            return False
        # Mathematically eliminated teams aren't "in a playoff race":
        # even winning out can't reach the cutoff.
        season_len = g.get("season_len")
        cutoff = g.get("cutoff_pts")
        pts = g.get("pts")
        if season_len and cutoff is not None and pts is not None:
            remaining = max(0, int(season_len) - int(g["gp"] or 0))
            if int(pts) + 2 * remaining < int(cutoff):
                return False
        return True
    except Exception:
        return False


def _presser_question_eligible(entry, gctx):
    """True when the entry's premise holds tonight. Never raises; a gate
    that blows up excludes the question (fail closed)."""
    try:
        gate = entry.get("when")
        if gate is None:
            return True
        return bool(gate(gctx))
    except Exception:
        return False


def _g_won(g):
    return g["won"] is True


def _g_lost(g):
    return g["won"] is False


_STIRRER_QUESTIONS = [

    _q("“There's a sense the room is frustrated — fair or unfair?”", when=_g_lost),
    _q("“Fans are calling this a wasted season. Your response?”", when=_g_losing_stretch),
    _q("“Is the coach's message still getting through in here?”", when=_g_lost),
    _q("“Another loss — at what point does this become a pattern?”", when=_g_home_loss_pattern),
    _q("“The power play has gone quiet. Is it personnel or is it the system?”", when=_g_lost),
    _q("“There's talk the core of this team might not be the answer. Fair?”", when=_g_lost),
    _q("“Your goaltender has been left out to dry a lot lately. What's going on in front of him?”", when=_g_lost),
    _q("“Do you feel the pressure building in this room?”", when=_g_lost),
    _q("“The effort was questioned after that one. What's your take?”", when=_g_lost),
    _q("“Is this team tough enough to play against when it matters?”"),
    _q("“The fans are losing patience. Do they have a point?”", when=_g_home_skid),
    _q("“The trade rumors are getting louder. Is it a distraction in here?”", when=_g_deadline_window),
    _q("“You've dropped a lot of points to teams below you in the standings. Why?”", when=_g_lost),
    _q("“Is the leadership group doing enough right now?”", when=_g_lost),
    _q("“The penalty kill is bleeding goals. Who's accountable for that?”", when=_g_lost),
    _q("“Some are saying this team plays soft. Your response?”", when=_g_lost),
    _q("“How much longer can this losing stretch go before something has to change?”", when=_g_losing_stretch),
    _q("“The coach keeps shuffling the lines. Is he searching for answers?”", when=_g_lost),
    _q("“Do you think this group still believes it can turn this around?”", when=_g_lost),
    _q("“Your five-on-five play has dried up. What's missing?”", when=_g_lost),
    _q("“There were some empty seats tonight. What do you say to the fans staying home?”", when=_g_lost),
    _q("“Is the room still together, or is it fracturing?”", when=_g_fracture),
    _q("“You've been outworked in back-to-back games. Is that effort or execution?”", when=_g_lost),
    _q("“The captain has been quiet on the scoresheet. Is that a concern?”", when=_g_lost),
    _q("“At what point do moral victories stop being enough?”", when=_g_lost),
    _q("“The losses keep piling up — is this a slump, or is this just who this team is now?”", when=_g_deep_skid),

]
_LOYALIST_QUESTIONS = [

    _q("“What did you like about the group's compete level tonight?”"),
    _q("“How close is this team to putting it all together?”"),
    _q("“How rewarding is it to see the young guys contributing like this?”"),
    _q("“What does a win like this do for the confidence in the room?”", when=_g_won),
    _q("“Your penalty kill was outstanding tonight. What was working?”", when=_g_won),
    _q("“How much fun is this group having right now?”", when=_g_won),
    _q("“The forecheck was relentless. Is that the identity you want?”", when=_g_won),
    _q("“What can you say about the play of your goaltender tonight?”"),
    _q("“How important was the start you got in the first period?”"),
    _q("“This team seems to be finding its game. What changed?”", when=_g_won),
    _q("“How special is it to win in front of this crowd?”", when=_g_won),
    _q("“Your depth scoring has come alive. How big is that for this team?”", when=_g_won),
    _q("“What does it say about the room that you closed this one out?”", when=_g_won),
    _q("“How much pride does this group take in its defensive game?”"),
    _q("“The power play is clicking. What's the key to it right now?”", when=_g_won),
    _q("“How good does it feel to reward the fans with this kind of effort?”", when=_g_won),
    _q("“What impressed you most about the team's compete tonight?”"),
    _q("“How valuable is the leadership in this room during a stretch like this?”"),
    _q("“Your team seems to thrive in close games. Why is that?”", when=_g_won),
    _q("“What does a performance like this say about where this team is headed?”", when=_g_playoff_race),
    _q("“You're right in the thick of a playoff race. How is this group handling the pressure of meaningful games?”", when=_g_playoff_race),

]
_NEUTRAL_QUESTIONS = [

    _q("“Walk us through the game from your perspective.”"),
    _q("“What was the difference tonight?”"),
    _q("“What did you see on the ice tonight?”"),
    _q("“How would you describe the pace of that game?”"),
    _q("“What adjustments did you make as the game went on?”"),
    _q("“How did special teams factor into the result?”"),
    _q("“What was the key stretch of the game for you?”"),
    _q("“How did you feel about your five-on-five play?”"),
    _q("“What did the coaching staff emphasize between periods?”"),
    _q("“How did the goaltending hold up at both ends?”"),
    _q("“What worked for you in the offensive zone?”"),
    _q("“How did you handle their forecheck tonight?”"),
    _q("“What was the mood on the bench in the third period?”"),
    _q("“How did the game change after the first goal?”"),
    _q("“What did you make of the physicality out there?”"),
    _q("“How important were the faceoffs tonight?”"),
    _q("“What did you think of the team's discipline?”"),
    _q("“How did you generate your scoring chances?”"),
    _q("“What was different about your defensive-zone coverage?”"),
    _q("“How did the ice conditions affect the play?”"),
    _q("“What did you see from the back end tonight?”"),
    _q("“How did you manage the puck in the neutral zone?”"),
    _q("“What stood out to you about the opponent's game?”"),
    _q("“How did you feel about the team's energy from puck drop?”"),
    _q("“What will you take from this game going forward?”"),
    _q("“With the trade deadline closing in, how does the room block out the noise?”", when=_g_deadline_window),
    _q("“What's the message in the room when the losses start stacking up like this?”", when=_g_losing_stretch),
    _q("“Every point matters at this stage of the season. How do you approach a game like this?”", when=_g_playoff_race),

]


def _pick_reporter(market: str, league: Any, rng: random.Random,
                   adversarial_boost: bool = False) -> Optional[Reporter]:
    reps = reporters_for(market, league)
    if not reps:
        return None
    prof = market_of(market)
    weights = []
    for r in reps:
        w = 1.0
        if r.archetype == "stirrer":
            w = prof["adversarial"] / 50.0 + (0.5 if adversarial_boost else 0.0)
        elif r.archetype == "loyalist":
            w = prof["loyalty"] / 50.0
        weights.append(max(0.1, w))
    return rng.choices(reps, weights=weights, k=1)[0]


# ---------------------------------------------------------------------------
# R11: premise-driven persona framing.
#
# The old quote path rendered every persona through one flat template --
# only the question bank differed per archetype, so a stirrer and a
# loyalist told the "same story" with the same body text. R11 moves the
# persona distinction to the template level: the premise (who, which
# team, win/loss, answer texture) is rendered through per-persona
# template banks with distinct diction, emphasis, and framing.
#
#   stirrer  -> interrogation framing: conflict diction, fan pressure,
#               consequences. The scrum is an inquest.
#   loyalist -> clubhouse framing: compete diction, togetherness,
#               silver linings. The scrum is a defense of the room.
#   neutral  -> wire framing: plain record of who said what.
#
# Banks are keyed by result ("win"/"loss"); neutral is result-agnostic
# ("game"). No template string is shared between persona banks -- that
# is what makes a blind read unable to match two personas' outputs to
# the same template. If a quote event lacks a usable result, rendering
# falls back to the neutral wire format (no false win/loss claim).
# ---------------------------------------------------------------------------

_R11_STIRRER_FRAMES = {
    "win": [
        "Two points for {team}, and still no easy night at the podium: "
        "{reporter} pressed {player} -- {question} {texture} {quote}",
        "The win didn't buy {team} any peace in the scrum. {reporter} went "
        "straight at {player}: {question} {quote}",
        "Even with the result secured, the questions in the {team} room had "
        "teeth. {reporter} to {player}: {question} {quote}",
        "{reporter} wasn't in a congratulatory mood after the {team} win, "
        "grilling {player}: {question} {texture} {quote}",
        "The scoreboard says {team} won; the press row wasn't so sure the "
        "questions were done. {reporter} put it to {player}: {question} "
        "{quote}",
        "{player} took the podium for {team} expecting softballs and got "
        "{reporter} instead: {question} {texture} {quote}",
    ],
    "loss": [
        "{heat}The loss was only the start of the {team} post-mortem. "
        "{reporter} turned the screws on {player}: {question} {quote}",
        "Nobody in the {team} room was getting off easy tonight -- "
        "{reporter} made sure of that, grilling {player}: {question} "
        "{texture} {quote}",
        "Another one slips away from {team}, and the questions are getting "
        "louder. {reporter} to {player}: {question} {quote}",
        "{heat}{reporter} didn't wait for the wound to close, pressing "
        "{player}: {question} {quote}",
        "The fans are restless and the press row smells blood: {reporter} "
        "put {player} on the spot -- {question} {texture} {quote}",
        "Post-game in the {team} room felt like an inquest, and {reporter} "
        "led it, asking {player}: {question} {quote}",
    ],
}

_R11_LOYALIST_FRAMES = {
    "win": [
        "The {team} room was still buzzing when {player} faced the cameras. "
        "Asked {question} he didn't hesitate: {quote}",
        "You could feel this one in the building -- {team} earned it, and "
        "{player} summed it up for {reporter}: {question} {quote}",
        "That's the {team} hockey the fans came to see. {player}, to "
        "{reporter}: {question} {texture} {quote}",
        "Big nights build belief, and {player} wasn't shy about it after "
        "the {team} win. {reporter} asked: {question} {quote}",
        "The compete was there from puck drop, and {player} knew it. On the "
        "{team} win, to {reporter}: {question} {quote}",
        "{reporter} got the whole mood of the {team} room in one answer "
        "from {player}: {question} {texture} {quote}",
    ],
    "loss": [
        "It wasn't the night {team} wanted, but nobody hid from it. "
        "{player} stood in for {reporter}: {question} {texture} {quote}",
        "Tough one for {team}, and {player} took the bullet at the podium. "
        "Asked {question} he said: {quote}",
        "{heat}The result stings, but the room's together -- {player} made "
        "that clear to {reporter}: {question} {quote}",
        "{reporter} asked the hard one after the {team} loss -- {question} "
        "{player} didn't duck it: {quote}",
        "Nobody's quitting on this {team} group, and {player} said as much "
        "post-game: {question} {quote}",
        "The compete didn't match the result for {team} tonight; {player} "
        "owned that with {reporter}: {question} {texture} {quote}",
    ],
}

_R11_NEUTRAL_FRAMES = {
    "game": [
        "Post-game ({team}): {player} to {reporter}: {question} {quote}",
        "Final ({team}): {reporter} asked {player}: {question} He answered: "
        "{quote}",
        "{team} post-game -- {player} with {reporter}: {question} {quote}",
    ],
}

_R11_FRAMES = {
    "stirrer": _R11_STIRRER_FRAMES,
    "loyalist": _R11_LOYALIST_FRAMES,
    "neutral": _R11_NEUTRAL_FRAMES,
}

# Answer texture: how the player's delivery reads, per persona voice.
# {player} is substituted at render time.
_R11_TEXTURE = {
    "stirrer": {
        "great": "{player} didn't flinch.",
        "bland": "The answer came clipped and short.",
        "awkward": "He clearly wanted out of there.",
    },
    "loyalist": {
        "great": "{player} was all smiles.",
        "bland": "Pure room-speak, and he meant it.",
        "awkward": "He kept it short and honest.",
    },
    "neutral": {"great": "", "bland": "", "awkward": ""},
}

# Heated-loss lead-in (heated_loss or a spiraling club). Only used by
# templates carrying the {heat} slot; everyone else passes "". Kept as a
# standalone sentence so it reads clean ahead of any template opener.
_R11_HEAT = {
    "stirrer": "The skid is impossible to ignore. ",
    "loyalist": "In a tough stretch, every answer matters. ",
    "neutral": "",
}


_R11_SLOT_RE = re.compile(
    r"\{(player|team|reporter|question|quote|texture|heat)\}")


def _r11_fill(template: str, slots: Dict[str, str]) -> str:
    """Slot substitution in a SINGLE pass over the template. Questions and
    quotes are free text and may contain braces -- or even slot-shaped
    text like "{heat}". A sequential .replace() would splice replacement
    text into the content (and str.format() would choke on stray braces),
    so one regex pass over the template only: content braces are never
    touched."""
    return _R11_SLOT_RE.sub(lambda m: slots[m.group(1)], template)


def _frame_quote_story(ev: Dict[str, Any],
                       rng: Optional[random.Random] = None) -> str:
    """R11: render a post-game quote event through persona-driven framing.

    The premise is (team, player, reporter, question, quote, result,
    outcome, heated); the persona (ev["archetype"]) selects the template
    bank. Same premise through two personas yields structurally distinct
    stories -- distinct diction, emphasis, and framing -- not one shared
    template with a different question stapled on. Never raises -- not
    even on non-dict input (normalized up front, so the except handler's
    own ev.get() calls can't re-raise): on any failure it degrades to
    the pre-R11 flat format.
    """
    if not isinstance(ev, dict):
        ev = {}
    try:
        arch = str(ev.get("archetype") or "neutral").strip().lower()
        bank = _R11_FRAMES.get(arch) or _R11_FRAMES["neutral"]
        result = str(ev.get("result") or "").strip().lower()
        templates = bank.get(result) or _R11_FRAMES["neutral"]["game"]
        r = random if rng is None else rng
        template = r.choice(templates)
        outcome = str(ev.get("outcome") or "bland").strip().lower()
        tex_bank = _R11_TEXTURE.get(arch) or _R11_TEXTURE["neutral"]
        texture = tex_bank.get(outcome, tex_bank.get("bland", ""))
        player = str(ev.get("player") or "")
        texture = _r11_fill(texture, {"player": player})
        heat = _R11_HEAT.get(arch, "") if ev.get("heated") else ""
        slots = {
            "player": player,
            "team": str(ev.get("team") or ""),
            "reporter": str(ev.get("reporter") or "the beat reporter"),
            "question": str(ev.get("question") or ""),
            "quote": str(ev.get("quote") or ""),
            "texture": texture,
            "heat": heat,
        }
        return _r11_fill(template, slots)
    except Exception:
        return (f"Post-game ({ev.get('team')}): {ev.get('player')} to "
                f"{ev.get('reporter')}: {ev.get('question')} "
                f"{ev.get('quote')}")


def _pick_interviewee(team: Any, league: Any, rng: random.Random,
                      loser_side: bool = False) -> Optional[Any]:
    """Hockey Night in Canada rule: a different player every night."""
    roster = [p for p in (getattr(team, "roster", []) or [])
              if not getattr(p, "is_injured", False)]
    if not roster:
        return None
    recent = set(getattr(league, "media_recent_faces", []) or [])
    pool = [p for p in roster if getattr(p, "id", None) not in recent]
    if not pool:
        pool = roster
    if loser_side:
        # After a bad loss the captain faces the music.
        cap = _captain_of(team)
        if cap is not None and cap in pool:
            return cap
    # Star of the night: best player available, with a little randomness
    # so it's not the same superstar 82 nights a year.
    scored = sorted(((_overall(p) + rng.uniform(-6, 6), p) for p in pool),
                    reverse=True)
    pick = scored[0][1]
    try:
        faces = league.media_recent_faces
        faces.append(getattr(pick, "id", None))
        league.media_recent_faces = faces[-12:]
    except Exception:
        pass
    return pick


# ---------------------------------------------------------------------------
# The nightly show
# ---------------------------------------------------------------------------

def _spiraling(team: Any) -> bool:
    return _games_played(team) >= 10 and _win_pct(team) <= 0.400


def _playoff_context(league: Any, home_team: Any,
                     away_team: Any) -> Optional[Dict[str, Any]]:
    """None in the regular season; otherwise round / game number /
    elimination flags. Defensive: any missing piece -> regular season."""
    try:
        bracket = getattr(league, "playoff_bracket", None)
        series_map = getattr(bracket, "playoff_series", None)
        if not series_map:
            return None
        hn, an = _team_name(home_team), _team_name(away_team)
        for round_key, series_list in series_map.items():
            for s in series_list or []:
                names = {_team_name(getattr(s, "team1", None)),
                         _team_name(getattr(s, "team2", None))}
                if {hn, an} <= names and not getattr(s, "is_complete", True):
                    w1 = int(getattr(s, "team1_wins", 0) or 0)
                    w2 = int(getattr(s, "team2_wins", 0) or 0)
                    gp = int(getattr(s, "games_played", 0) or 0)
                    elim = (w1 == 3 or w2 == 3)
                    return {"round": getattr(s, "round_name", round_key),
                            "game_number": gp + 1,
                            "is_elimination": elim,
                            "is_game_7": gp == 6}
    except Exception:
        pass
    return None


def _gm_of(team: Any) -> Optional[Any]:
    """Best-effort GM lookup; None is fine (we write around it)."""
    try:
        for stf in getattr(team, "staff", []) or []:
            if "General Manager" in str(
                    getattr(getattr(stf, "role", None), "value", "")):
                return stf
    except Exception:
        pass
    return None


def _bump(roster: List[Any], attr: str, delta: float,
          predicate=None) -> None:
    for p in roster or []:
        try:
            if predicate is not None and not predicate(p):
                continue
            cur = _f(p, attr, 70)
            setattr(p, attr, max(1, min(100, cur + delta)))
        except Exception:
            continue


def _record(team: Any, event_type: str, text: str,
            morale_delta: int = 0, tone: str = "neutral") -> None:
    try:
        import reputation_system as _rs
        _rs.record_team_event(team, event_type, text,
                              morale_delta=morale_delta, tone=tone)
    except Exception:
        pass


def _is_leader(player: Any, team: Any) -> bool:
    if _captain_of(team) is player:
        return True
    return _f(player, "leadership", 50) >= 75


_PLAYOFF_QUOTES = [
    "“It's the playoffs. Nothing else matters but the next one.”",
    "“We knew it would be tight. We'll be ready for the next one.”",
    "“Full credit to them. We've got to be better.”",
    "“You don't get style points this time of year.”",
    "“It's one game. We regroup and get ready for the next one.”",
    "“Both teams are giving everything. That's playoff hockey.”",
    "“We expected a battle and that's what we got.”",
    "“You've got to earn every inch this time of year.”",
    "“We like our game. We just have to stick with it.”",
    "“Every shift matters. We know that.”",
    "“We weren't good enough in some areas. We'll fix it.”",
    "“That's the playoffs. You move on quick.”",
    "“We trust our group. We've been here before.”",
    "“No excuses. We need to be better next game.”",
    "“The margin for error is small. We have to be sharper.”",
    "“We played our game in stretches. We need sixty minutes of it.”",
    "“It's a seven-game series for a reason. We stay the course.”",
    "“We knew they'd push. We have to push back harder.”",
    "“Special teams, goaltending, details — that's what decides these games.”",
    "“We don't panic in here. We never have.”",
    "“One shift at a time. That's all you can control.”",
    "“The fans were incredible. We want to give them more.”",
    "“We've got to win our battles. It starts there.”",
    "“It's about desperation now. Whoever wants it more.”",
    "“We left it all out there. Sometimes that's not enough, and you learn from it.”",
]

_STANDUP_QUOTES = [
    "“That's on all of us in here. You don't hang that on one guy.”",
    "“We win together, we lose together. That's the room we've got.”",
    "“Ask me about our team. I'm not pointing fingers at anyone.”",
    "“I'll take the questions. That's my job as the captain of this team.”",
    "“We didn't compete hard enough, and that starts with me.”",
    "“You can write what you want about me, but leave the young guys out of it.”",
    "“I'm not hiding from this one. We weren't good enough.”",
    "“The room is fine. We just didn't execute, and I'll wear that.”",
    "“Point the finger at me. I didn't lead the way tonight.”",
    "“We've got character in here. One bad night doesn't change that.”",
    "“I didn't have my best stuff. The guys deserved better from their captain.”",
    "“This is on the leadership group. We'll be better.”",
    "“We're not making excuses in here. We lost, and we own it.”",
    "“The effort wasn't there from the drop of the puck. That's unacceptable, starting with me.”",
    "“I've been in this league long enough to know you answer for nights like this.”",
    "“Nobody in that room quit. We just didn't get it done.”",
    "“You want somebody to blame, blame me. The guys battled.”",
    "“We win as a team and we lose as a team. Tonight we lost, and that's on all of us.”",
    "“I'm proud of this group. We'll answer the bell next game.”",
    "“That's not who we are. We'll show you who we are next time out.”",
]


# ---------------------------------------------------------------------------
# Personality-driven likelihoods. Who steps up is who they are, not a dice
# roll: the same guy behaves the same way all season, and across the league
# you get every shade -- the saint captain, the hothead leader, the
# players' coach, the control freak who shields his kids. Flat chances are
# gone; every probability below is built from attributes.
# ---------------------------------------------------------------------------

def _clamp_p(p: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, p))


def _bullet_likelihood(player: Any, team: Any, heated_loss: bool) -> float:
    """A leader takes the bullet when he's wired that way: high leadership,
    low controversy (doesn't make it about himself), composure to face the
    cameras. The C multiplies it -- that's literally the job. Hotheads get
    discounted: the room knows they'd turn it into a show."""
    lead = _f(player, "leadership", 50)
    comp = _f(player, "composure", 50)
    cont = _f(player, "controversy", 30)
    p = (0.05 + 0.45 * (lead / 100.0) + 0.20 * ((100.0 - cont) / 100.0)
         + 0.10 * (comp / 100.0))
    if _captain_of(team) is player:
        p *= 1.25
    if heated_loss:
        p *= 1.15  # the room needs it most after a bad one
    if cont >= 60:
        p *= 0.70  # guys tune out the hothead's noble act
    return _clamp_p(p, 0.05, 0.80)


def _shield_likelihood(coach: Any, player: Any) -> float:
    """A coach steps in front of his guy when protecting people is his
    nature: man-management first, then leadership, then the control freak's
    instinct that nobody talks to his players but him. Kids get covered
    far more than veterans."""
    mm = _f(coach, "man_management", 50)
    lead = _f(coach, "leadership", 50)
    ctrl = _f(coach, "control_need", 50)
    try:
        age = int(getattr(player, "age", 26) or 26)
    except Exception:
        age = 26
    p = (0.05 + 0.50 * (mm / 100.0) + 0.15 * (lead / 100.0)
         + 0.10 * (ctrl / 100.0))
    if age <= 23:
        p += 0.20
    return _clamp_p(p, 0.05, 0.90)


def _rally_speaker(team: Any):
    """Who gives the intermission word, by personality score. The best
    voice in the room wins -- a saint captain outranks a flat coach."""
    cap = _captain_of(team)
    coach = _head_coach_of(team)
    best, best_attr = None, 0.0
    if cap is not None:
        score = _f(cap, "leadership", 50) / 100.0 + 0.10
        if score > best_attr:
            best, best_attr = ("captain", cap), score
    if coach is not None:
        score = _f(coach, "motivating", 50) / 100.0
        if score > best_attr:
            best, best_attr = ("coach", coach), score
    if best is None or best_attr < 0.55:
        return None, 0.0
    return best[1], best_attr


def _rally_likelihood(speaker_attr: float, went_ot: bool,
                      avg_morale: float) -> float:
    """The better the voice, the more likely it speaks. Overtime and a
    flat room pull it out of people."""
    p = 0.05 + 0.50 * speaker_attr
    if went_ot:
        p *= 1.2
    if avg_morale < 60:
        p += 0.10  # someone has to say something
    return _clamp_p(p, 0.05, 0.85)


def _gm_backing_likelihood(gm: Any, narr: Any) -> float:
    """Steady GMs go on the record for their people; volatile ones let
    them twist. A burning hot-seat story forces even quiet GMs out."""
    cont = _f(gm, "controversy", 40) if gm is not None else 40
    heat = 0.0
    try:
        heat = float(getattr(narr, "heat", 0.0) or 0.0)
    except Exception:
        pass
    p = (0.008 + 0.06 * (heat / 100.0)
         + 0.025 * ((100.0 - cont) / 100.0))
    return _clamp_p(p, 0.005, 0.12)


# ---------------------------------------------------------------------------
# Key moments + cooldowns. Leadership moments land on nights that matter --
# blood rivalries, the March push, a room that's spiraling, a story hanging
# over the team -- and then the room goes quiet for a while. Nobody gives a
# speech every Tuesday.
# ---------------------------------------------------------------------------

_MOMENT_COOLDOWNS = {"bullet": 5, "rally": 7, "shield": 4, "backing": 15}
# Narrative ignition (Muck 2026-10-02): old cooldowns (8/10/6/25) meant the
# room's voices went silent for weeks. In an 84-game season these now fire
# roughly: bullet 16x, rally 12x, shield 21x, backing 5x -- present but not
# spammy.


def _moment_clock(team: Any) -> int:
    return int(getattr(team, "media_games_covered", 0) or 0)


def _moment_ready(team: Any, kind: str) -> bool:
    try:
        last = (getattr(team, "media_moment_cd", None) or {}).get(kind)
        if last is None:
            return True
        return _moment_clock(team) - int(last) >= _MOMENT_COOLDOWNS[kind]
    except Exception:
        return True


def _mark_moment(team: Any, kind: str) -> None:
    try:
        cd = getattr(team, "media_moment_cd", None)
        if not isinstance(cd, dict):
            cd = {}
        cd[kind] = _moment_clock(team)
        team.media_moment_cd = cd
    except Exception:
        pass


def _key_moment_boost(league: Any, team: Any, opponent: Any,
                      game_date: Any) -> float:
    """1.0 on a random Tuesday; up to ~2x when the night matters."""
    boost = 1.0
    try:
        import reputation_system as _rs
        rivalries = getattr(league, "rivalries", None) or []
        heat = _rs.get_rivalry_heat(rivalries, team, opponent).get(
            "heat", 0)
        if heat >= 50:
            boost *= 1.4
    except Exception:
        pass
    try:
        month = getattr(game_date, "month", 0) or 0
        if month in (3, 4):
            boost *= 1.25  # the March/April push
    except Exception:
        pass
    try:
        if _spiraling(team):
            boost *= 1.3  # a sinking room needs a voice
        if _narrative_for(_team_name(team), league) is not None:
            boost *= 1.3  # a story hanging over them
    except Exception:
        pass
    return min(2.0, boost)


def cover_game(league: Any, home_team: Any, away_team: Any,
               winner: Any, loser: Any,
               scores: Tuple[int, int], went_ot: bool,
               game_date: Optional[date] = None,
               rng: Optional[random.Random] = None,
               tonight_recorded: bool = True,
               log: Any = None, team_stats: Any = None
               ) -> List[Dict[str, Any]]:
    """Cover one finished game. Returns event dicts for the caller to route.

    Event kinds: quote, fine, beef, shutdown, narrative_spawn, narrative_poke.
    Cheap by design: two roster scans, a handful of rolls. Never raises.

    tonight_recorded: True when tonight's result is already in
    team.recent_results (user-game path: _process_single_game_result runs
    first). False on the batch path, where _record_game_result runs after
    the presser. Defaults True -- the violation-safe direction (a wrong
    True only suppresses gated questions; a wrong False overcounts the
    streak and could surface a premise-violating question).
    """
    rng = rng or random
    events: List[Dict[str, Any]] = []
    try:
        return _cover_game_inner(league, home_team, away_team, winner, loser,
                                 scores, went_ot, game_date, rng, events,
                                 tonight_recorded=tonight_recorded,
                                 log=log, team_stats=team_stats)
    except Exception:
        return events


def _cover_game_inner(league, home_team, away_team, winner, loser,
                      scores, went_ot, game_date, rng, events,
                      tonight_recorded=True, log=None, team_stats=None):
    ensure_media_state(league)
    home_name = _team_name(home_team)
    prof = market_of(home_name)

    # Low-intensity markets often have no scrum at all.
    if rng.random() > prof["intensity"] / 110.0:
        return events

    hs, aws = (scores or (0, 0))[:2]
    try:
        diff = abs(int(hs) - int(aws))
    except Exception:
        diff = 0
    home_won = winner is home_team
    heated_loss = diff >= 4 or (went_ot and not home_won)
    loser_spiraling = _spiraling(loser)

    # Context matters. In an elimination game / Game 7 the rooms close:
    # no narrative pokes, no beefs, no stonewalls, no pop-offs -- just
    # brief, respectful scrums. Earlier playoff rounds are muted too.
    poctx = _playoff_context(league, home_team, away_team)
    big_game = bool(poctx and (poctx["is_elimination"]
                               or poctx["is_game_7"]))
    playoffs = poctx is not None
    if big_game and rng.random() < 0.4:
        return events  # both rooms closed tonight
    try:
        home_team.media_games_covered = _moment_clock(home_team) + 1
    except Exception:
        pass
    import locker_room
    night = locker_room.read(log, team_stats, home_team, away_team,
                             scores, went_ot)
    ctx = {"big_game": big_game, "playoffs": playoffs, "night": night,
           "key_boost": _key_moment_boost(league, home_team, away_team,
                                          game_date)}

    # ---- 1. The interview ----
    interviewee = _pick_interviewee(home_team, league, rng,
                                    loser_side=(not home_won and heated_loss))
    if rng.random() < .6:       # everybody wants the man of the moment
        interviewee = locker_room.hero(
            home_team, locker_room.side(night, home_team)) or interviewee
    reporter = None
    if interviewee is not None:
        reporter = _pick_reporter(
            home_name, league, rng,
            adversarial_boost=(not home_won and loser_spiraling
                               and not playoffs))
        if reporter is not None:
            _run_interview(league, home_team, interviewee, reporter,
                           home_won, heated_loss, loser_spiraling,
                           game_date, rng, events, ctx,
                           tonight_recorded=tonight_recorded,
                           playoffs=playoffs)

    # The travelling beat: one man in the other room, some nights.
    if rng.random() < market_of(_team_name(away_team))["intensity"] / 300.0:
        visitor = _pick_interviewee(away_team, league, rng,
                                    loser_side=home_won and heated_loss)
        follower = _pick_reporter(_team_name(away_team), league, rng)
        if visitor is not None and follower is not None:
            _run_interview(league, away_team, visitor, follower,
                           not home_won, heated_loss, _spiraling(away_team),
                           game_date, rng, events, ctx,
                           tonight_recorded=tonight_recorded,
                           playoffs=playoffs)

    # ---- 2. Coach availability ----
    _run_coach_availability(league, home_team, home_name, reporter,
                            heated_loss, loser_spiraling, game_date,
                            rng, events, ctx, won=home_won)

    # ---- 3. Narrative watch: regular season only. Playoffs freeze the
    # silly stuff -- nobody starts a goalie controversy in May.
    if not playoffs:
        _maybe_spawn_narrative(league, loser, game_date, rng, events)
        # Narrative ignition: winners get context arcs too (Cup window,
        # legacy chase for contenders; prospect watch for rebuilds).
        _maybe_spawn_context_narrative(league, winner, game_date, rng, events)

    # ---- 4. Between-periods leadership: fully simmed, never interrupts.
    # A captain's/coach's intermission word in a tight game lifts the room.
    _room_leadership_moment(league, home_team, home_won, diff, went_ot,
                            game_date, rng, events, ctx)

    # ---- 5. The front office speaks: a steady GM with a burning story
    # goes on the record. Personality-gated, never scheduled, and rare
    # enough that it means something when it happens.
    if not playoffs:
        narr = _narrative_for(_team_name(home_team), league)
        if (_moment_ready(home_team, "backing")
                and rng.random()
                < _gm_backing_likelihood(_gm_of(home_team), narr)
                * ctx["key_boost"]):
            # Only an AI front office speaks on its own. A club a person
            # runs (the user or a multiplayer client) is never quoted in
            # its GM's name; the roll above still happens, so the random
            # sequence of every other event is unchanged.
            try:
                from game_classes import is_human_managed as _hm
                _human_home = bool(_hm(home_team))
            except Exception:
                _human_home = False
            if not _human_home:
                _mark_moment(home_team, "backing")
                _gm_backing(league, home_team, game_date, rng, events)

    return events


def _run_interview(league, team, player, reporter, won: bool,
                   heated_loss: bool, spiraling: bool,
                   game_date, rng, events,
                   ctx: Optional[Dict[str, Any]] = None,
                   tonight_recorded: bool = True,
                   playoffs: bool = False) -> None:
    ctx = ctx or {}
    pname = getattr(player, "full_name",
                    getattr(player, "last_name", "A player"))
    savvy = media_savvy(player)
    hot_head = _f(player, "controversy", 30) >= 60

    # Game 7 / elimination: brief and respectful. Nobody pops off, nobody
    # gets cute. Just hockey clichés, the way it really is.
    if ctx.get("big_game"):
        events.append({
            "kind": "quote",
            "team": _team_name(team),
            "player": pname,
            "reporter": reporter.name,
            "archetype": "neutral",
            "outcome": "bland",
            "result": "win" if won else "loss",
            "heated": False,  # R11: big-game rooms are muted by design
            "question": "“How do you sum this one up?”",
            "quote": rng.choice(_PLAYOFF_QUOTES),
        })
        return

    import locker_room
    night = ctx.get("night") or locker_room.read(
        None, None, team, None, (int(won), int(not won)), False)
    facts = locker_room.side(night, team)
    facts["won"] = bool(won)

    # Something happened between him and somebody over there: that's the
    # question, and what he says is remembered (locker_room).
    if facts["opp"] is not None and rng.random() < .5:
        said = locker_room.words_about(
            player, team, facts["opp"],
            getattr(league, "rivalries", None), game_date, rng)
        if said is not None:
            about = getattr(said["about"], "full_name", "him")
            events.append({
                "kind": "quote", "team": _team_name(team),
                "player": pname, "reporter": reporter.name,
                "archetype": "neutral", "outcome": "bland",
                "result": "win" if won else "loss",
                "heated": said["fired"],
                "question": f"“What did you make of {about}?”",
                "quote": said["quote"]})
            return

    # The captain takes the bullet: after a loss, a real leader doesn't
    # let the room get carved up -- he stands in front of it. Whether he
    # does is personality, not luck (see _bullet_likelihood) -- and it
    # doesn't happen every night (cooldown).
    if (not won and not ctx.get("playoffs") and _is_leader(player, team)
            and _moment_ready(team, "bullet")
            and rng.random() < _bullet_likelihood(player, team,
                                                  heated_loss)
            * ctx.get("key_boost", 1.0)):
        _mark_moment(team, "bullet")
        _leader_stands_up(league, team, player, pname, reporter,
                          game_date, rng, events)
        return

    # The frustration override: hot head + bad situation + heated loss.
    # Rare even then -- most guys just give a bland answer and leave.
    # Muted in the playoffs (everyone bites their tongue in May).
    outburst_p = 0.35 * (0.3 if ctx.get("playoffs") else 1.0)
    if (hot_head and not won and (heated_loss or spiraling)
            and rng.random() < outburst_p):
        _run_outburst(league, team, player, pname, reporter,
                      game_date, rng, events)
        return

    # Narrative poke: a stirrer smells blood. Not in the playoffs.
    narr = _narrative_for(_team_name(team), league)
    if (narr is not None and not ctx.get("playoffs")
            and reporter.archetype == "stirrer"
            and rng.random() < 0.15 + narr.heat / 400.0):
        _run_narrative_poke(league, team, player, pname, savvy,
                            reporter, narr, game_date, rng, events, ctx,
                            won=won)
        return

    # A normal night: the quote, shaped by who's holding the mic.
    if savvy >= 70:
        outcome = "great" if rng.random() < 0.6 else "bland"
    elif savvy >= 40:
        outcome = "awkward" if rng.random() < 0.2 else "bland"
    else:
        r = rng.random()
        outcome = "awkward" if r < 0.4 else ("great" if r > 0.92 else "bland")
    big = locker_room.moments(player, facts, team)
    if big and outcome != "awkward" and rng.random() < .75:
        quote = rng.choices([q for _w, q in big],
                            weights=[w for w, _q in big])[0]
    else:
        quote = locker_room.stock(_QUOTES, outcome, facts, rng)
    q_pool = (_STIRRER_QUESTIONS if reporter.archetype == "stirrer"
              else _LOYALIST_QUESTIONS if reporter.archetype == "loyalist"
              else _NEUTRAL_QUESTIONS)
    # R13: premise-gated selection. The gate context is the interviewed
    # team's post-game state (the presser runs after results are recorded).
    # Ungated questions are always eligible, so the pool can't drain dry;
    # the fallback below is pure belt-and-suspenders.
    gctx = _presser_gate_ctx(league, team, won, game_date,
                              tonight_recorded=tonight_recorded,
                              playoffs=playoffs)
    eligible = [e for e in q_pool
                if _presser_question_eligible(e, gctx)
                and locker_room.holds(e["q"], facts)]
    if not eligible:
        eligible = [e for e in q_pool if e.get("when") is None]
    q_pool = eligible or q_pool
    events.append({
        "kind": "quote",
        "team": _team_name(team),
        "player": pname,
        "reporter": reporter.name,
        "archetype": reporter.archetype,
        "outcome": outcome,
        # R11: the premise the persona framing renders from.
        "result": "win" if won else "loss",
        "heated": bool(heated_loss or spiraling),
        "question": rng.choice(q_pool)["q"],
        "quote": quote,
    })
    if outcome == "great":
        # A great quote nudges the room, barely.
        try:
            player.morale = max(1, min(100, _f(player, "morale", 70) + 1))
        except Exception:
            pass


def _run_outburst(league, team, player, pname, reporter,
                  game_date, rng, events) -> None:
    """The rare pop-off. Two flavors: officials (fine) or the room (messy)."""
    team_name = _team_name(team)
    if rng.random() < 0.5:
        amount = int(rng.choice([2500, 5000]))
        events.append({
            "kind": "fine",
            "name": pname,
            "team": team_name,
            "amount": amount,
            "reason": ("criticizing the officiating after the loss -- "
                       "“I'm not going to sit here and pretend that was "
                       "fair.”"),
        })
        try:
            league.media_fines.append({"date": game_date, "name": pname,
                                       "team": team_name, "amount": amount,
                                       "reason": "criticizing officiating"})
        except Exception:
            pass
    else:
        events.append({
            "kind": "outburst_room",
            "team": team_name,
            "player": pname,
            "reporter": reporter.name if reporter else "beat reporter",
            "quote": ("“I'm sick of answering for everybody. Some guys in "
                      "here need to look in the mirror.”"),
        })
        try:
            player.controversy = max(0, min(100, _f(player, "controversy") + 3))
            player.team_chemistry = max(
                0, min(100, _f(player, "team_chemistry", 60) - 2))
        except Exception:
            pass
    # Stirrers gain credibility from a real pop-off; fans eat it up either way.
    if reporter is not None and reporter.archetype == "stirrer":
        reporter.credibility = min(100, reporter.credibility + 4)


def _leader_stands_up(league, team, player, pname, reporter,
                     game_date, rng, events) -> None:
    """A leader takes the bullet for the room. The guys notice."""
    team_name = _team_name(team)
    roster = list(getattr(team, "roster", []) or [])
    _bump(roster, "happiness", 1)
    # The kids who are struggling feel it most.
    low = sorted(roster, key=lambda p: _f(p, "morale", 70))[:2]
    for p in low:
        _bump([p], "morale", 1)
    narr = _narrative_for(team_name, league)
    if narr is not None:
        narr.heat = max(0, narr.heat - 15)
    _record(team, "leadership_stand",
            f"{pname} stood in front of the room after the loss and took "
            f"every question himself. The guys noticed.", morale_delta=1,
            tone="up")
    events.append({
        "kind": "defense",
        "team": team_name,
        "player": pname,
        "reporter": reporter.name if reporter else "beat",
        "quote": rng.choice(_STANDUP_QUOTES),
        "note": (f"{pname} took the bullet for the room -- no fingers "
                 f"pointed anywhere but at himself."),
    })


def _narrative_for(team_name: str, league: Any) -> Optional[Narrative]:
    narrs = [n for n in (getattr(league, "media_narratives", []) or [])
             if n.team_name == team_name]
    return max(narrs, key=lambda n: n.heat) if narrs else None


def _run_narrative_poke(league, team, player, pname, savvy, reporter,
                        narr, game_date, rng, events,
                        ctx: Optional[Dict[str, Any]] = None,
                        won: bool = False) -> None:
    """The Draisaitl moment: a ridiculous narrative meets a composed player
    and dies on camera -- or meets a rattled one and grows legs.

    Before either, a good coach may step in front of his guy -- especially
    a young one. That's what the good ones do. Whether he does is who he
    is (see _shield_likelihood), not a coin flip."""
    coach = _head_coach_of(team)
    kb = (ctx or {}).get("key_boost", 1.0)
    if (coach is not None and _moment_ready(team, "shield")
            and rng.random() < _shield_likelihood(coach, player) * kb):
        _mark_moment(team, "shield")
        cname = getattr(coach, "full_name",
                        getattr(coach, "last_name", "The coach"))
        narr.heat = max(0, narr.heat - 10)
        _bump([player], "morale", 2)
        _record(team, "coach_shield",
                f"{cname} cut off the {narr.title.lower()} questions and "
                f"took them himself. {pname} didn't have to say a word.",
                morale_delta=1, tone="up")
        events.append({
            "kind": "shield",
            "team": _team_name(team),
            "coach": cname,
            "player": pname,
            "reporter": reporter.name,
            "narrative": narr.title,
            "quote": ("“You're asking about a kid. Ask me about our team "
                      "game -- that's my job, not his.”"),
        })
        return
    if savvy >= 65:
        # Shut down. Cold.
        try:
            league.media_narratives.remove(narr)
        except Exception:
            pass
        reporter.credibility = max(0, reporter.credibility - 8)
        reporter.fan_approval = max(0, reporter.fan_approval - 10)
        events.append({
            "kind": "shutdown",
            "team": _team_name(team),
            "player": pname,
            "reporter": reporter.name,
            "narrative": narr.title,
            "quote": "“That's a ridiculous question. I'm done with this one.”",
        })
    elif savvy <= 45:
        narr.heat = min(100, narr.heat + 15)
        events.append({
            "kind": "narrative_poke",
            "team": _team_name(team),
            "player": pname,
            "reporter": reporter.name,
            "narrative": narr.title,
            "note": (f"{pname} stumbled through the answer -- the "
                     f"{narr.title.lower()} story isn't going away."),
        })
    else:
        narr.heat = max(0, narr.heat - 5)
        events.append({
            "kind": "quote",
            "team": _team_name(team),
            "player": pname,
            "reporter": reporter.name,
            "archetype": reporter.archetype,
            "outcome": "bland",
            # R11: the premise the persona framing renders from.
            "result": "win" if won else "loss",
            "heated": False,
            "question": f"“Is there anything to the {narr.title.lower()} talk?”",
            "quote": "“We're focused on our game. That's all I can tell you.”",
        })


def _run_coach_availability(league, team, team_name, reporter,
                            heated_loss, spiraling, game_date,
                            rng, events,
                            ctx: Optional[Dict[str, Any]] = None,
                            won: bool = False) -> None:
    ctx = ctx or {}
    coach = _head_coach_of(team)
    if coach is None:
        return
    cname = getattr(coach, "full_name",
                    getattr(coach, "last_name", "The coach"))
    controversy = _f(coach, "controversy", 40)
    control = _f(coach, "control_need", 50)

    # Even the prickliest coach shows up for a Game 7 scrum.
    if ctx.get("big_game"):
        return

    # How the microphones suit him, in this town (second_career).
    from second_career import media_ease
    ease = media_ease(coach, team)
    if not won and abs(ease) >= .15:
        # He explains a loss and the town gives him a day, or he makes it
        # worse and it is the story tomorrow.
        from fan_sentiment import nudge_fan_sentiment
        nudge_fan_sentiment(team, .5 * ease, "", game_date)
        if ease < 0:
            coach.morale = max(1, float(getattr(
                coach, "morale", 65) or 65) + .8 * ease)

    # The Tortorella: stonewalls the scrum, eventually gets fined for it.
    stonewall = controversy / 100.0 * 0.5 + control / 100.0 * 0.5
    if stonewall >= 0.60 and rng.random() < 0.35:
        n = int(getattr(coach, "media_stonewalls", 0) or 0) + 1
        try:
            coach.media_stonewalls = n
        except Exception:
            pass
        if n >= 3:
            amount = 25000
            events.append({
                "kind": "fine",
                "name": cname,
                "team": team_name,
                "amount": amount,
                "role": "coach",
                "reason": ("failing to meet league media obligations -- "
                           "third straight scrum cut short"),
            })
            try:
                league.media_fines.append(
                    {"date": game_date, "name": cname, "team": team_name,
                     "amount": amount, "reason": "skipping media availability"})
                coach.media_stonewalls = 0
            except Exception:
                pass
        else:
            events.append({
                "kind": "quote",
                "team": team_name,
                "player": cname,
                "reporter": reporter.name if reporter else "beat",
                "archetype": "neutral",
                "outcome": "bland",
                # R11: the premise the persona framing renders from.
                "result": "win" if won else "loss",
                "heated": False,
                "question": "“Coach, what happened out there tonight?”",
                "quote": "“I'm not getting into it. We're done here.”",
            })
        return

    # Coach vs stirrer: arguments that escalate across meetings.
    # Nobody's fighting the press in the playoffs -- too much at stake.
    beef_p = 0.30 * (0.5 if ctx.get("playoffs") else 1.0) * (1.0 - .7 * ease)
    if (reporter is not None and reporter.archetype == "stirrer"
            and controversy >= 55 and rng.random() < beef_p):
        beef = next((b for b in league.coach_media_beefs
                     if b.reporter_id == reporter.id
                     and b.coach_name == cname), None)
        if beef is None:
            beef = CoachMediaBeef(cname, reporter.id, reporter.name,
                                  team_name)
            league.coach_media_beefs.append(beef)
            prev_level = 0
        else:
            prev_level = beef.level
            beef.level = min(3, prev_level + 1)
        beef.days_quiet = 0
        reporter.fan_approval = max(0, reporter.fan_approval - 5)
        if beef.level >= 3 and prev_level < 3:
            # Full circus, once: a genuine distraction, then it burns out.
            try:
                for p in (getattr(team, "roster", []) or []):
                    m = _f(p, "morale", 70)
                    p.morale = max(1, min(100, m - 1))
            except Exception:
                pass
        events.append({
            "kind": "beef",
            "team": team_name,
            "coach": cname,
            "reporter": reporter.name,
            "level": beef.level,
        })


def _maybe_spawn_narrative(league, loser, game_date, rng, events) -> None:
    """Losing grows storylines. Rare, capped league-wide, most fizzle.
    Narrative ignition (Muck 2026-10-02): 0.05 -> 0.12. The old rate meant
    ~4 storylines per team per season; the league felt storyless."""
    narrs = getattr(league, "media_narratives", None)
    if narrs is None or len(narrs) >= 6:
        return
    if rng.random() >= 0.12:
        return
    team_name = _team_name(loser)
    if _narrative_for(team_name, league) is not None:
        return  # one storyline per team at a time
    if not _spiraling(loser):
        return

    coach = _head_coach_of(loser)
    cap = _captain_of(loser)
    kind, title, subjects = None, "", []
    if coach is not None and rng.random() < 0.45:
        cname = getattr(coach, "full_name",
                        getattr(coach, "last_name", "the coach"))
        kind, title = "hot_seat", f"{cname} on the hot seat in {team_name}"
    elif cap is not None and rng.random() < 0.6:
        pname = getattr(cap, "full_name", getattr(cap, "last_name", "the captain"))
        kind = "leadership"
        title = f"Questions about the leadership in {team_name}"
        subjects = [getattr(cap, "id", "")]
    else:
        # Goalie controversy: the backup is outplaying the starter.
        goalies = [p for p in (getattr(loser, "roster", []) or [])
                   if str(getattr(getattr(p, "primary_position", None),
                                  "value", "")).upper() == "G"]
        if len(goalies) >= 2:
            try:
                g = sorted(goalies,
                           key=lambda p: _f(p, "save_percentage", 0.9),
                           reverse=True)
                if _f(g[0], "save_percentage", 0) - _f(g[1], "save_percentage", 0) > 0.010:
                    kind, title = "goalie", f"Goalie controversy brewing in {team_name}"
            except Exception:
                pass
    if kind is None:
        # Trade chatter: someone wants out, or a miserable star on a loser.
        for p in (getattr(loser, "roster", []) or []):
            if getattr(p, "transfer_requested", False):
                pname = getattr(p, "full_name", getattr(p, "last_name", "A star"))
                kind, title = "trade_rumor", f"{pname} trade chatter"
                subjects = [getattr(p, "id", "")]
                break
    if kind is None:
        return
    narr = Narrative(kind, team_name, title, subjects)
    narrs.append(narr)
    events.append({"kind": "narrative_spawn", "team": team_name,
                   "narrative": title})


def _maybe_spawn_context_narrative(league, team, game_date, rng, events) -> None:
    """Team-context storylines: rebuilds and contenders get different narratives.

    Narrative ignition (Muck 2026-10-02): the old system only spawned storylines
    for spiraling losers. A rebuild's story should feel different from a
    contender's -- prospect watch vs Cup window, trust-the-process vs legacy chase.
    Called for the WINNER (contender arcs) and for young teams (rebuild arcs).
    Never raises.
    """
    try:
        narrs = getattr(league, "media_narratives", None)
        if narrs is None or len(narrs) >= 8:  # slightly higher cap for variety
            return
        team_name = _team_name(team)
        if _narrative_for(team_name, league) is not None:
            return  # one storyline per team at a time
        # Only ~8% per game -- these are season arcs, not nightly noise.
        if rng.random() >= 0.08:
            return

        roster = list(getattr(team, "roster", []) or [])
        if not roster:
            return

        # Team context: contender (high win%) vs rebuild (young roster, low win%).
        try:
            wpct = _win_pct(team)
        except Exception:
            wpct = 0.5
        try:
            avg_age = sum(int(getattr(p, "age", 28) or 28) for p in roster) / len(roster)
        except Exception:
            avg_age = 28

        kind, title, subjects = None, "", []
        is_contender = wpct >= 0.60
        is_rebuild = avg_age <= 25.5 and wpct < 0.50

        if is_rebuild and rng.random() < 0.5:
            # Prospect watch: the kids are the story.
            try:
                kids = [p for p in roster
                        if int(getattr(p, "age", 99) or 99) <= 22]
                if kids:
                    kid = max(kids, key=lambda p: _overall(p))
                    kname = getattr(kid, "full_name",
                                    getattr(kid, "last_name", "the kid"))
                    kind = "prospect_watch"
                    title = f"{kname} is the future in {team_name} -- and the future is now"
                    subjects = [getattr(kid, "id", "")]
                else:
                    kind = "trust_process"
                    title = f"Trust the process? {team_name} is betting on patience"
            except Exception:
                kind = "trust_process"
                title = f"Trust the process? {team_name} is betting on patience"
        elif is_contender and rng.random() < 0.5:
            # Cup window / legacy chase: the pressure is the story.
            # History-aware (Muck 2026-10-02): the narrative remembers --
            # defending champs, droughts, and past glory shape the story.
            _last_cup_year = None
            _cup_drought = None
            try:
                _lh = getattr(league, "league_history", None)
                if _lh is None:
                    # Try game_manager -> app chain
                    _gm = getattr(league, "game_manager", None)
                    _lh = getattr(_gm, "league_history", None) if _gm else None
                if _lh is not None:
                    _seasons = getattr(_lh, "seasons", []) or []
                    for _s in reversed(_seasons):
                        if _s.get("champion") == team_name:
                            _last_cup_year = _s.get("year")
                            break
                    if _last_cup_year is not None:
                        try:
                            _cy = int(getattr(game_date, "year", 0) or 0)
                            _cup_drought = _cy - int(_last_cup_year)
                        except Exception:
                            pass
            except Exception:
                pass
            try:
                vets = [p for p in roster
                        if int(getattr(p, "age", 0) or 0) >= 33
                        and _overall(p) >= 82]
                if vets and rng.random() < 0.6:
                    vet = max(vets, key=lambda p: _overall(p))
                    vname = getattr(vet, "full_name",
                                    getattr(vet, "last_name", "the veteran"))
                    kind = "legacy_chase"
                    title = f"{vname} is running out of chances at the Cup"
                    subjects = [getattr(vet, "id", "")]
                else:
                    kind = "cup_window"
                    if _last_cup_year is not None and _cup_drought == 1:
                        title = f"Defending the crown: {team_name} goes back-to-back?"
                    elif _last_cup_year is not None and _cup_drought is not None and _cup_drought <= 3:
                        title = f"{team_name} won it in {_last_cup_year} -- can they do it again?"
                    elif _last_cup_year is not None:
                        title = f"{_cup_drought} years since {team_name}'s last Cup -- is this the year?"
                    else:
                        title = f"The window is open in {team_name} -- is this the year?"
            except Exception:
                kind = "cup_window"
                title = f"The window is open in {team_name} -- is this the year?"

        if kind is None:
            return
        narr = Narrative(kind, team_name, title, subjects)
        narrs.append(narr)
        events.append({"kind": "narrative_spawn", "team": team_name,
                       "narrative": title})
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Between-periods leadership + the front office speaking up.
# Fully simmed, never interrupts: these resolve inside the sim and land
# as room effects + a line in the news feed.
# ---------------------------------------------------------------------------

def _room_leadership_moment(league, team, won: bool, diff: int,
                            went_ot: bool, game_date, rng, events,
                            ctx: Dict[str, Any]) -> None:
    """The intermission word. In a tight game, somebody stands up between
    periods and says the thing the room needs. No cameras, no drama --
    just a small lift the guys feel. Never in an elimination game: the
    stakes already have everyone's full attention."""
    if ctx.get("big_game"):
        return
    if not (diff <= 2 or went_ot):
        return  # blowouts don't get speeches; they get bag skates
    roster = list(getattr(team, "roster", []) or [])
    if not roster:
        return
    speaker, speaker_attr = _rally_speaker(team)
    if speaker is None:
        return
    if not _moment_ready(team, "rally"):
        return
    avg_morale = sum(_f(p, "morale", 70) for p in roster) / len(roster)
    if (rng.random() >= _rally_likelihood(speaker_attr, went_ot,
                                          avg_morale)
            * ctx.get("key_boost", 1.0)):
        return
    _mark_moment(team, "rally")
    speaker_name = getattr(speaker, "full_name",
                           getattr(speaker, "last_name", "The captain"))
    if _captain_of(team) is speaker:
        quote = ("Between periods, with the game on the line, "
                 f"{speaker_name} stood up and told the room to empty "
                 f"the tank.")
    else:
        quote = (f"{speaker_name} said the quiet part out loud between "
                 f"periods -- and the room responded.")
    lift = 2 if won else 1
    _bump(roster, "happiness", lift)
    _record(team, "intermission_rally", quote, morale_delta=lift, tone="up")
    events.append({"kind": "rally", "team": _team_name(team),
                   "speaker": speaker_name, "note": quote})


def gm_public_backing(league: Any, team: Any, target: str = "room",
                      game_date: Optional[date] = None,
                      rng: Optional[random.Random] = None,
                      user_triggered: bool = False) -> Dict[str, Any]:
    """A GM goes on the record for his people. target: 'room' | 'coach' |
    a Player (backs that player). Public so the Morale window can offer it
    to the user; the AI path calls it rarely on its own.

    Effects are deliberately small: a public vote of confidence steadies
    a room, it doesn't fix a broken team.
    """
    rng = rng or random
    # Once per game day (morale farming): a repeat backing today
    # changes nothing and reports itself as already done.
    try:
        import reputation_system as _rs
        if user_triggered:
            soon = _rs._too_soon(team, "gm_backing",
                                 "You only just stood up for them.")
            if soon is not None:
                return {"ok": False, "target": target,
                        "reason": soon["text"], "text": soon["text"],
                        "too_soon": True,
                        "event": {"kind": "backing",
                                  "team": _team_name(team)}}
        if _rs._same_day_event(team, "gm_backing") is not None:
            return {"ok": False, "target": target,
                    "reason": "already backed today",
                    "event": {"kind": "backing",
                              "team": _team_name(team)}}
        if user_triggered:
            _rs.use_action(team, "gm_backing")
    except Exception:
        pass
    team_name = _team_name(team)
    roster = list(getattr(team, "roster", []) or [])
    gm = _gm_of(team)
    gm_name = (getattr(gm, "full_name", getattr(gm, "last_name", None))
               if gm is not None else None) or f"The {team_name} GM"
    result: Dict[str, Any] = {"ok": True, "target": target}
    if target == "coach":
        coach = _head_coach_of(team)
        cname = (getattr(coach, "full_name",
                         getattr(coach, "last_name", "the coach"))
                 if coach is not None else "the coach")
        narr = next((n for n in (getattr(league, "media_narratives", []) or [])
                     if n.team_name == team_name and n.kind == "hot_seat"),
                    None)
        if narr is not None:
            narr.heat = max(0, narr.heat - 20)
        if coach is not None:
            try:
                coach.gm_trust = max(0, min(100,
                                           _f(coach, "gm_trust", 70) + 3))
                import fallouts
                fallouts.coach_backed(team)
            except Exception:
                pass
        _bump(roster, "happiness", 1)
        _record(team, "gm_backing",
                f"{gm_name} gave {cname} an unequivocal public vote of "
                f"confidence. The hot-seat talk cooled.",
                morale_delta=1, tone="up")
        result.update({"coach": cname,
                       "quote": ("“Let me be clear: this is our coach. "
                                 "The noise stops here.”")})
    elif target == "room":
        _bump(roster, "happiness", 2)
        _bump(roster, "morale", 1)
        # One backing, several ways to say it -- the wording follows the
        # room's temperature. (The feed dedupes identical same-day entries,
        # so repeats never spam.)
        try:
            mood_vals = [float(getattr(p, "happiness", 70) or 70)
                         for p in roster]
            mood = sum(mood_vals) / len(mood_vals) if mood_vals else 70.0
        except Exception:
            mood = 70.0
        _variants = [
            (3.0,
             f"{gm_name} went on the record for the room: the group "
             f"in there is the group he believes in.",
             "\u201cI believe in the twenty-three guys in "
             "that room. That's my statement.\u201d"),
            (2.0,
             f"{gm_name} told the press the panic is outside the "
             f"building, not in it.",
             "\u201cThe noise is out there. In here, we're "
             "fine.\u201d"),
            (2.0 if mood < 60 else 0.5,
             f"{gm_name} backed the group -- then challenged them to "
             f"prove him right.",
             "\u201cI believe in them. Now it's on them to show "
             "it.\u201d"),
            (1.5,
             f"{gm_name} kept it brief: he believes in this group, "
             f"full stop.",
             "\u201cI believe in this group. Next question.\u201d"),
        ]
        _eligible = [(w, t, q) for (w, t, q) in _variants if w > 0]
        _total = sum(w for w, _, _ in _eligible)
        _roll = rng.random() * _total
        _acc = 0.0
        _text, _quote = _eligible[0][1], _eligible[0][2]
        for _w, _t, _q in _eligible:
            _acc += _w
            if _roll < _acc:
                _text, _quote = _t, _q
                break
        _record(team, "gm_backing", _text, morale_delta=2, tone="up")
        result.update({"quote": _quote})
    else:
        # A specific player.
        player = target
        pname = getattr(player, "full_name",
                        getattr(player, "last_name", "the player"))
        _bump([player], "morale", 2)
        _bump([player], "happiness", 2)
        import fallouts
        fallouts.said_in_public(team, player, "supportive")
        for n in (getattr(league, "media_narratives", []) or []):
            if (n.team_name == team_name
                    and getattr(player, "id", None) in (n.subjects or [])):
                n.heat = max(0, n.heat - 15)
        _record(team, "gm_backing",
                f"{gm_name} publicly backed {pname}: “He's part of what "
                f"we're building here.”", morale_delta=1, tone="up")
        result.update({"player": pname,
                       "quote": ("“He's part of what we're building here. "
                                 "I'm not entertaining anything else.”")})
    result["event"] = {"kind": "backing", "team": team_name,
                       "gm": gm_name, "quote": result["quote"]}
    return result


def _gm_backing(league, team, game_date, rng, events) -> None:
    """Rare AI front-office statement, routed into the news feed."""
    try:
        narr = _narrative_for(_team_name(team), league)
        target = "coach" if (narr is not None and narr.kind == "hot_seat") else "room"
        res = gm_public_backing(league, team, target, game_date, rng)
        events.append(res["event"])
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Daily decay: stories cool, beefs go quiet, reporters drift to the middle
# ---------------------------------------------------------------------------

def media_daily_tick(league: Any,
                     rng: Optional[random.Random] = None) -> None:
    """Cheap once-a-day maintenance. Never raises."""
    try:
        ensure_media_state(league)
        narrs = league.media_narratives
        league.media_narratives = [n for n in narrs if _tick_narrative(n)]
        for b in league.coach_media_beefs:
            b.days_quiet += 1
        league.coach_media_beefs = [b for b in league.coach_media_beefs
                                    if b.days_quiet < 7]
        for r in league.reporters:
            r.credibility += (50.0 - r.credibility) * 0.02
            r.fan_approval += (50.0 - r.fan_approval) * 0.02
    except Exception:
        pass


def _tick_narrative(n: Narrative) -> bool:
    # A story opens around 45: about two weeks of games, not two nights.
    n.heat -= 3.0
    return n.heat > 0


# ---------------------------------------------------------------------------
# Routing: turn events into headlines / news
# ---------------------------------------------------------------------------

FINE_ANSWER_SENT = ("Your answer went to the league office. The result "
                    "shows here once the host confirms it.")
FINE_NOT_YOURS = "This fine was issued to another club."


def _route_fine_answer_to_host(app: Any, data: Dict[str, Any],
                               choice: str) -> bool:
    """Multiplayer client: send the answer to the host, which owns the
    fines ledger. Returns True when routed (caller must not touch local
    state, which the next sync replaces). False on the host and in
    single-player."""
    gm = app if hasattr(app, "_mp_client_mode") else getattr(
        app, "game_manager", None)
    probe = getattr(gm, "_mp_client_mode", None)
    if not callable(probe) or not probe():
        return False
    msg_id = ""
    try:
        msgs = getattr(getattr(getattr(gm, "user_team", None), "inbox",
                               None), "messages", None) or []
        key = (str(data.get("fine_name", "")),
               str(data.get("fine_team", "")),
               str(data.get("fine_date", ""))[:10])
        for m in msgs:
            if getattr(m, "action_type", None) != "media_fine_response":
                continue
            md = getattr(m, "action_data", None) or {}
            if md is data or (
                    str(md.get("fine_name", "")),
                    str(md.get("fine_team", "")),
                    str(md.get("fine_date", ""))[:10]) == key:
                msg_id = str(getattr(m, "id", "") or "")
                break
    except Exception:
        msg_id = ""
    from mp_routes import _mp_route
    return bool(_mp_route(gm, "media_fine_answer", {
        "message_id": msg_id,
        "choice": "accept" if choice == "accept" else "appeal"}))


def _appeal_won(app: Any, fine: Dict[str, Any]) -> bool:
    """One appeal in four is heard. Settled by the fine and the career, so
    going back to an earlier save does not roll it again."""
    gm = getattr(app, "game_manager", None) or app
    key = "|".join(str(x) for x in (
        "fine-appeal", getattr(gm, "rng_seed", None), fine.get("fine_name"),
        fine.get("fine_team"), str(fine.get("fine_date", ""))[:10]))
    return random.Random(key).random() < 0.25


def resolve_fine_appeal(app: Any, action_data: Dict[str, Any],
                        choice: str = "appeal",
                        acting_team: Any = None) -> str:
    """Resolve a GM's answer to a league fine (Wave C D36).

    Performative by design, per Muck's call: no cap teeth, no suspensions
    changed. appeal: 25% the league halves the fine (min $1,000), otherwise
    it stands and the league office notes the whining. accept: the fine is
    paid, professionalism noted. Updates the media_fines ledger record and
    stamps the action data. Returns the outcome text. Never raises.

    acting_team is the club answering (the multiplayer host passes the
    remote club; default is the local user's club). Only the fined club
    may answer: any other club gets FINE_NOT_YOURS and nothing changes.
    A multiplayer client routes the answer to the host instead.
    """
    import random
    try:
        data = action_data or {}
        if data.get("responded"):
            return str(data.get("outcome", ""))
        name = str(data.get("fine_name", ""))
        team = str(data.get("fine_team", ""))
        if acting_team is None:
            acting_team = getattr(app, "user_team", None)
            if acting_team is None:
                acting_team = getattr(getattr(app, "game_manager", None),
                                      "user_team", None)
        acting_name = str(getattr(acting_team, "team_name", "") or "")
        if team and acting_name and acting_name != team:
            return FINE_NOT_YOURS
        try:
            if _route_fine_answer_to_host(app, data, choice):
                data["responded"] = True
                data["outcome"] = FINE_ANSWER_SENT
                return FINE_ANSWER_SENT
        except Exception:
            pass
        amount = int(data.get("fine_amount", 0) or 0)
        fdate = str(data.get("fine_date", ""))[:10]

        league = getattr(getattr(app, "game_manager", None), "league", None)
        if league is None:
            league = getattr(app, "league", None)
        record = None
        try:
            for f in (getattr(league, "media_fines", None) or []):
                if str(f.get("name", "")) != name:
                    continue
                if str(f.get("team", "")) != team:
                    continue
                if str(f.get("date", ""))[:10] != fdate:
                    continue
                # Match the amount as issued: after a successful
                # appeal the ledger amount is the reduced figure, so
                # a duplicate copy (still carrying the original
                # amount) matches on original_amount instead.
                try:
                    amounts = {int(f.get("amount", 0) or 0)}
                    if f.get("original_amount") is not None:
                        amounts.add(int(f.get("original_amount") or 0))
                except Exception:
                    continue
                if amount not in amounts:
                    continue
                record = f
                break
        except Exception:
            record = None

        # One-shot at the ledger (persisted in the save): a duplicate
        # message copy with fresh action_data cannot re-roll the
        # appeal or re-accept a fine that was already answered.
        if record is not None and (
                record.get("appealed")
                or str(record.get("status", ""))
                in ("accepted", "reduced", "upheld")):
            outcome = str(record.get("outcome", "") or
                          "This fine has been answered.")
            data["responded"] = True
            data["outcome"] = outcome
            if record.get("amount") is not None:
                try:
                    data["fine_amount"] = int(record.get("amount") or 0)
                except Exception:
                    pass
            return outcome

        if choice == "accept":
            outcome = (f"You accepted the ${amount:,} fine on {name}. Paid "
                       f"in full, no further comment -- the league office "
                       f"appreciates the professionalism.")
            status = "accepted"
        elif _appeal_won(app, data):
            new_amount = max(1000, amount // 2)
            outcome = (f"Appeal heard. The league reduced {name}'s fine "
                       f"from ${amount:,} to ${new_amount:,} -- a rare "
                       f"moment of mercy from the head office.")
            status = "reduced"
            data["fine_amount"] = new_amount
        else:
            outcome = (f"Appeal denied. The league stands by the "
                       f"${amount:,} fine on {name} -- and the head office "
                       f"made a note of the complaining.")
            status = "upheld"

        if record is not None:
            try:
                record["appealed"] = True
                record["status"] = status
                record["outcome"] = outcome
                record.setdefault("original_amount", amount)
                if status == "reduced":
                    record["amount"] = int(data.get("fine_amount", amount))
            except Exception:
                pass
        data["responded"] = True
        data["outcome"] = outcome
        # A little media memory either way.
        try:
            if status in ("reduced", "upheld") and random.random() < 0.4:
                add = getattr(app, "add_news", None)
                if add is not None:
                    add("Media notebook: " + (
                        f"{team} won their appeal -- {name}'s fine cut in "
                        f"half." if status == "reduced" else
                        f"{team}'s appeal went nowhere -- {name} pays the "
                        f"full ${amount:,}."))
        except Exception:
            pass
        return outcome
    except Exception:
        return "The league office lost your paperwork. The fine stands."


def _open_arc_for_narrative(app: Any, ev: Dict[str, Any],
                            game_date: Optional[date]) -> None:
    """R10: open a story arc for a narrative_spawn event that carries a
    hot-seat or trade-rumor storyline. The event itself only holds the
    team + title, so the Narrative object (kind, subjects) is re-found
    on league.media_narratives; other narrative kinds are ignored.

    Entity keys match the daily_news buckets ("coach:<name>" /
    "player:<id>"), so open_arc's per-(kind, entity) idempotency means a
    same-day daily_news story for the same coach/player cannot
    double-open. Initiation stays a pure function of the story firing --
    resolvability is never consulted here. Never raises."""
    try:
        team_name = str(ev.get("team") or "").strip()
        title = str(ev.get("narrative") or "").strip()
        if not team_name or not title:
            return
        league = getattr(app, "league", None)
        narrs = getattr(league, "media_narratives", None) or []
        kind = ""
        subjects: List[str] = []
        for _n in narrs:
            try:
                if (str(getattr(_n, "team_name", "") or "") == team_name
                        and str(getattr(_n, "title", "") or "") == title):
                    kind = str(getattr(_n, "kind", "") or "")
                    subjects = list(getattr(_n, "subjects", None) or [])
                    break
            except Exception:
                continue
        import story_arcs as _sa
        from narrative_ledger import (ARC_KIND_HOT_SEAT,
                                      ARC_KIND_TRADE_RUMOR)
        if kind == "hot_seat":
            # The narrative was spawned for whoever holds the chair; name
            # him via the same chair read the detector resolves against
            # so initiation and resolution can never disagree.
            coach_name = _sa._current_coach_name(app, team_name)
            if not coach_name:
                return
            _sa.note_story_fired(
                app, ARC_KIND_HOT_SEAT, f"coach:{coach_name}",
                {"coach_name": coach_name, "team_name": team_name},
                game_date)
        elif kind == "trade_rumor":
            pid = subjects[0] if subjects else None
            pl, tm = _sa._find_player(app, pid)
            if pl is None or pid is None:
                return
            try:
                fn = str(getattr(pl, "first_name", "") or "").strip()
                ln = str(getattr(pl, "last_name", "") or "").strip()
                full = (getattr(pl, "full_name", None)
                        or f"{fn} {ln}".strip())
                full = str(full or "").strip()
            except Exception:
                full = ""
            if not full or "Unknown" in full:
                return
            _sa.note_story_fired(
                app, ARC_KIND_TRADE_RUMOR, f"player:{pid}",
                {"player_name": full, "player_id": pid,
                 "team_name": (_sa._team_name_of(tm) or team_name)},
                game_date)
    except Exception:
        pass


def route_events(app: Any, events: List[Dict[str, Any]],
                 game_date: Optional[date] = None) -> int:
    """Deliver cover_game events. Headlines for the spicy stuff, news feed
    for quotes. Returns count delivered. Never raises."""
    n = 0
    for ev in events or []:
        try:
            kind = ev.get("kind")
            if kind in ("fine", "beef", "shutdown"):
                import headlines
                spec = {"kind": {"fine": "media_fine",
                                 "beef": "media_beef",
                                 "shutdown": "narrative_shutdown"}[kind]}
                spec.update({k: v for k, v in ev.items() if k != "kind"})
                # Wave C (D36): a fine on a human-managed club is
                # appealable -- the GM answers for it in the inbox.
                if kind == "fine":
                    try:
                        _human = {getattr(t, "team_name", "")
                                  for t in headlines.human_teams(app)}
                        if spec.get("team") in _human:
                            spec["appealable"] = True
                    except Exception:
                        pass
                if headlines.deliver_spec(app, spec):
                    n += 1
            elif kind in ("quote", "outburst_room", "narrative_spawn",
                          "narrative_poke", "defense", "shield",
                          "backing", "rally"):
                add = getattr(app, "add_news", None)
                if add is not None:
                    add(_news_line(ev))
                    n += 1
                    # R10: a hot-seat or trade-rumor storyline reaching the
                    # player opens a story arc -- the same contract as the
                    # daily_news buckets. Initiation is a pure function of
                    # the story firing; open_arc is idempotent per
                    # (kind, entity), so a same-day daily_news story for
                    # the same coach/player cannot double-open.
                    if kind == "narrative_spawn":
                        _open_arc_for_narrative(app, ev, game_date)
        except Exception:
            continue
    return n


def _news_line(ev: Dict[str, Any]) -> str:
    kind = ev.get("kind")
    if kind == "quote":
        # R11: persona-driven premise framing. _frame_quote_story never
        # raises -- on any failure it degrades internally to the pre-R11
        # flat format.
        return _frame_quote_story(ev)
    if kind == "outburst_room":
        return (f"{ev.get('player')} ({ev.get('team')}) unloads post-game: "
                f"{ev.get('quote')}")
    if kind == "narrative_spawn":
        return f"Media notebook: {ev.get('narrative')}."
    if kind == "narrative_poke":
        return (f"{ev.get('reporter')} pressed {ev.get('player')} on the "
                f"{ev.get('narrative')} story. {ev.get('note')}")
    if kind == "defense":
        return (f"{ev.get('player')} ({ev.get('team')}) stood up for the "
                f"room: {ev.get('quote')} {ev.get('note')}")
    if kind == "shield":
        return (f"{ev.get('coach')} ({ev.get('team')}) stepped in front of "
                f"{ev.get('player')}: {ev.get('quote')}")
    if kind == "backing":
        return (f"{ev.get('gm')} goes on the record: {ev.get('quote')}")
    if kind == "rally":
        return f"Room note ({ev.get('team')}): {ev.get('note')}"
    return "Media: something happened."
