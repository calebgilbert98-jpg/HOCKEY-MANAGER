# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Single development authority (Item 9).

Before this module, attribute growth had many independent writers, each
with its own ceiling (or none) and no shared accounting:

  * monthly engine (player_development_system) -- 1/12 texture, capped
  * pipeline weekly texture (pipeline_live) -- capped by potential_info
  * star nudge (star_development) -- +3 attrs/month, NO ceiling
  * practice sessions (enhanced_practice_system) -- fractional, NO
    ceiling, repeatable same-day (spam = growth)
  * weekly skills practice (dressing_room) -- +0.4, NO ceiling
  * season-goal reward (season_goals) -- +4 x2 attrs, NO ceiling
  * training programs (apply_training_effects) -- capped, unwired
  * EOS yearly curve (Player.age_one_year) -- the main engine

A young star on a practice-spamming club stacked all of them on top of
the yearly curve: the same season was paid three or four times and the
potential ceiling was advisory. This module is now the ONE gate every
in-season writer passes through, and the yearly curve settles against
the same ledger:

  * Ceiling: no positive delta may push an attribute above the player's
    potential cap (+ATTR_CAP_TOLERANCE for signature-attribute shape),
    and no positive delta lands at all once overall is at/above cap+1.
    Emergency fillers never develop (existing rule, enforced here too).
  * In-season texture budget: all in-season sources collectively may
    add at most texture_budget(age) positive attribute points per
    season. Sources compete for the same points -- practice choice and
    star form decide WHERE points land, not how many exist.
  * EOS settlement: age_one_year's rolled points are reduced by the
    in-season points already granted beyond EXPECTED_TEXTURE, so the
    season total is the yearly curve + normal texture regardless of
    how the texture was earned. Decline settles the same way.
  * Ledger: player.dev_ledger {season_age, pos, neg, by_source} for the
    live season; archived to player.dev_ledger_history at EOS settle
    (development screen renders both). Plain dicts, save-safe.

The yearly curve itself (gap closure, variance, grade/arc/env) is
unchanged -- this module only stops it being paid twice.
"""
from __future__ import annotations

from typing import Any, Dict

# Signature attributes may sit a little above the overall cap (a sniper's
# shot is not his overall); beyond this the ceiling is hard.
ATTR_CAP_TOLERANCE = 3
# Normal in-season texture the yearly curve was tuned alongside
# (monthly engine expectation ~2-4 pts/season). Points up to this are
# free; beyond it they come out of the EOS settlement.
EXPECTED_TEXTURE = 4.0

# Sources that draw on the in-season texture budget. "eos" settles
# against it instead of drawing.
TEXTURE_SOURCES = ("monthly", "pipeline", "star", "practice",
                   "weekly_skills", "season_goal", "training")


def texture_budget(age: Any) -> float:
    """Max positive in-season attribute points per season, by age."""
    try:
        a = int(age or 25)
    except (TypeError, ValueError):
        a = 25
    if a <= 20:
        return 14.0
    if a <= 23:
        return 12.0
    if a <= 27:
        return 8.0
    if a <= 31:
        return 5.0
    return 2.0


def _ledger(player: Any) -> Dict[str, Any]:
    led = getattr(player, "dev_ledger", None)
    age = getattr(player, "age", None)
    if not isinstance(led, dict) or led.get("season_age") != age:
        # A ledger from a previous age is stale (EOS settle normally
        # archives it; headless paths that only call age_one_year get a
        # fresh one here). Archive before replacing so history survives.
        if isinstance(led, dict) and (led.get("pos") or led.get("neg")):
            _archive(player, led)
        led = {"season_age": age, "pos": 0.0, "neg": 0.0,
               "by_source": {}}
        try:
            player.dev_ledger = led
        except Exception:
            pass
    return led


def _archive(player: Any, led: Dict[str, Any]) -> None:
    try:
        hist = getattr(player, "dev_ledger_history", None)
        if not isinstance(hist, list):
            hist = []
            player.dev_ledger_history = hist
        hist.append({"season_age": led.get("season_age"),
                     "pos": round(float(led.get("pos", 0) or 0), 2),
                     "neg": round(float(led.get("neg", 0) or 0), 2),
                     "by_source": dict(led.get("by_source") or {})})
        del hist[:-12]
    except Exception:
        pass


def ceiling(player: Any) -> float:
    """The one potential ceiling (band-aware via _potential_cap)."""
    try:
        return float(player._potential_cap())
    except Exception:
        pass
    try:
        return float(getattr(player, "potential", 76) or 76)
    except Exception:
        return 76.0


def overall(player: Any) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        return 0.0


def grant(player: Any, attr: str, delta: float, source: str) -> float:
    """Apply one attribute delta through the authority.

    Returns the delta actually applied (0.0 when refused/throttled).
    Positive deltas obey the ceiling + texture budget; negative deltas
    always land (decline is not rationed in-season) but are ledgered so
    EOS decline settles against them.
    """
    try:
        delta = float(delta or 0)
    except (TypeError, ValueError):
        return 0.0
    if delta == 0 or player is None or not hasattr(player, attr):
        return 0.0
    if bool(getattr(player, "emergency_filler", False)):
        return 0.0
    try:
        cur = float(getattr(player, attr) or 0)
    except Exception:
        return 0.0
    led = _ledger(player)
    if delta > 0:
        cap = ceiling(player)
        if overall(player) >= cap + 1:
            return 0.0
        room_attr = (cap + ATTR_CAP_TOLERANCE) - cur
        if room_attr <= 0:
            return 0.0
        budget_left = texture_budget(getattr(player, "age", 25)) \
            - float(led.get("pos", 0) or 0)
        if budget_left <= 0:
            return 0.0
        delta = min(delta, room_attr, budget_left, 100.0 - cur)
        if delta <= 0:
            return 0.0
    else:
        delta = max(delta, 1.0 - cur)
        if delta == 0:
            return 0.0
    new = cur + delta
    # Preserve int attributes as ints when the delta is whole.
    try:
        if isinstance(getattr(player, attr), int) \
                and float(delta).is_integer():
            setattr(player, attr, int(round(new)))
        else:
            setattr(player, attr, new)
    except Exception:
        return 0.0
    key = "pos" if delta > 0 else "neg"
    led[key] = float(led.get(key, 0) or 0) + abs(delta)
    by = led.setdefault("by_source", {})
    by[source] = round(float(by.get(source, 0) or 0) + delta, 3)
    return int(delta) if float(delta).is_integer() else delta


def grant_many(player: Any, deltas: Dict[str, float],
               source: str) -> Dict[str, float]:
    """Grant a {attr: delta} map; returns what actually landed."""
    out: Dict[str, float] = {}
    for attr, d in (deltas or {}).items():
        applied = grant(player, attr, d, source)
        if applied:
            out[attr] = applied
    return out


# Training decides which skills the yearly curve favours, never how much it
# gives. A full season's work (about 60 standard sessions) on a drill's main
# skill makes that skill three times as likely to be the one that grows, and a
# third as likely to be the one that slips once he is declining.
FULL_SEASON_WORK = 60.0
WORK_PULL = 2.0


def log_work(player: Any, skills: Dict[str, float], amount: float) -> None:
    """Note one training session's work, whether or not points landed."""
    work = _ledger(player).setdefault("work", {})
    for attr, weight in skills.items():
        if getattr(player, attr, None) is not None:
            work[attr] = round(float(work.get(attr, 0) or 0)
                               + weight * amount, 3)


def focus_weights(work: Any, growing: bool = True) -> Dict[str, float]:
    """{skill: how likely it is to be picked, next to 1.0 for the rest}."""
    out = {}
    for attr, done in (work or {}).items():
        pull = 1.0 + WORK_PULL * min(1.0, float(done) / FULL_SEASON_WORK)
        out[attr] = pull if growing else 1.0 / pull
    return out


def room_to_grow(player: Any) -> tuple:
    """(can training add points now, one sentence saying why or why not)."""
    if bool(getattr(player, "emergency_filler", False)):
        return False, "Emergency call-up: he does not develop."
    if overall(player) >= ceiling(player) + 1:
        if int(getattr(player, "age", 25) or 25) >= 28:
            return False, ("At his ceiling: no gains, but the skills he "
                           "trains hold up better as he ages.")
        return False, ("At his ceiling: training won't raise him further. "
                       "Playing above his level in NHL games can.")
    led = getattr(player, "dev_ledger", None)
    used = (float(led.get("pos", 0) or 0) if isinstance(led, dict)
            and led.get("season_age") == getattr(player, "age", None) else 0.0)
    budget = texture_budget(getattr(player, "age", 25))
    if used >= budget:
        return False, ("This season's training gains are used up. More work "
                       "still steers which skills grow in the summer.")
    return True, f"{budget - used:.1f} training points left this season."


# ---------------------------------------------------------------------------
# Seizing the chance
#
# Potential says where a player is expected to end up, not where he must. A
# player who keeps out-producing his rating, above all when he has just been
# handed a chance, gets better now and has his ceiling lifted. The bar is his
# own rating, so it rises with him: he has to keep doing it. A young player
# who is given a chance and drowns loses some of that ceiling again.
# ---------------------------------------------------------------------------
STRETCH_GAMES = 10          # NHL games judged at a time (goalies: starts)
FIRST_LOOK_GAMES = 8        # a call-up's first stretch is judged sooner
SEIZE_CHANCE = 1.15         # luck-sized swings above his level, with a chance
SEIZE_ANYWAY = 2.25         # ...and without one
SEASON_LIFT = 5.0           # most ceiling one season can add
CAREER_LIFT = 15.0
CAREER_DROP = -4.0
SEASON_SKILL = 24.0         # most skill points one season of this can add
LAST_LIFT_AGE = 33
FARM_SEASON = 0.65          # a farm or junior season this far above par

_SKILLS_BY_STORY = {
    "scoring": ("shooting", "shooting_accuracy", "shooting_power",
                "offensive_awareness", "off_the_puck", "one_timer",
                "wristshot", "composure", "slapshot"),
    "playmaking": ("passing", "passing_accuracy", "passing_creativity",
                   "vision", "hockey_iq", "stickhandling", "deking",
                   "composure"),
    "defending": ("defensive_awareness", "shot_blocking", "pokecheck",
                  "anticipation", "hockey_iq", "checking", "strength",
                  "composure"),
    "goaltending": ("goaltending", "reflexes", "positioning",
                    "rebound_control", "glove_hand", "stick_side",
                    "confidence", "focus", "composure"),
}


def moment_of(player: Any) -> Dict[str, Any]:
    """His record of chances taken and missed ({} if there is none)."""
    m = getattr(player, "moment", None)
    return m if isinstance(m, dict) else {}


def ceiling_lift(player: Any) -> float:
    """How far his own play has moved his ceiling."""
    try:
        return max(CAREER_DROP, min(CAREER_LIFT, float(
            moment_of(player).get("lift", 0.0) or 0.0)))
    except (TypeError, ValueError):
        return 0.0


def lift_this_season(player: Any) -> float:
    """This season's share of it; at the yearly birthday, the season just
    played."""
    m = moment_of(player)
    try:
        if int(getattr(player, "age", 0)) - int(m.get("age", -9)) > 1:
            return 0.0
        return float(m.get("season_lift", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _share(player: Any, age: int) -> float:
    """How much of a seized chance turns into lasting skill. Most for the
    young and the overlooked: a star having a big month is just a star."""
    return max(0.15, min(1.0, (90.0 - overall(player)) / 14.0)) * (1.0 if age <= 25 else 0.8 if age <= 28 else 0.55 if age <= 31
            else 0.3 if age <= LAST_LIFT_AGE else 0.0)


_COUNTS = ("games_played", "goals", "assists", "plus_minus",
           "time_on_ice", "saves", "shots_against")


def _counts(stats: Any) -> Dict[str, float]:
    return {k: float(getattr(stats, k, 0) or 0) for k in _COUNTS}


def _is_g(player: Any) -> bool:
    return getattr(getattr(player, "primary_position", None),
                   "name", "") == "GOALIE"


def _is_d(player: Any) -> bool:
    return "DEFENSE" in getattr(getattr(player, "primary_position", None),
                                "name", "")


def _group(player: Any) -> str:
    return "G" if _is_g(player) else "D" if _is_d(player) else "F"


def league_norms(players: list) -> Dict[str, Dict[int, float]]:
    """What a player of each rating is giving this season, by position:
    points a game, or save percentage. Read from the league itself, so the
    bar is what others like him do, and no rating has an easier one."""
    import math
    from mesh_system import _expected_points
    rows: Dict[str, list] = {"F": [], "D": [], "G": []}
    guess = {"F": 0.0, "D": 0.0}
    got = {"F": 0.0, "D": 0.0}
    for p in players:
        st = getattr(p, "stats", None)
        gp = float(getattr(st, "games_played", 0) or 0)
        if gp <= 0:
            continue
        g = _group(p)
        if g == "G":
            rows[g].append((overall(p), float(st.saves or 0),
                            float(st.shots_against or 0)))
            continue
        pts = float(st.goals + st.assists)
        rows[g].append((overall(p), pts, gp))
        got[g] += pts
        guess[g] += gp * _expected_points(p)
    shots = sum(r[2] for r in rows["G"])
    sv = (sum(r[1] for r in rows["G"]) + 905.0) / (shots + 1000.0)
    out: Dict[str, Dict[int, float]] = {}
    for g, have in rows.items():
        table = out[g] = {}
        scale = got[g] / guess[g] if g != "G" and guess[g] and got[g] else 1.0
        for ovr in range(40, 101):
            if g == "G":
                prior, trust = sv + (ovr - 82) * 0.0008, 1500.0
            else:
                prior = scale * (0.75 if g == "D" else 1.0) * 0.30 \
                    * math.exp(4.5 * (ovr / 100.0 - 0.654))
                trust = 60.0
            done, size = prior * trust, trust
            for o, a, n in have:
                w = math.exp(-((o - ovr) / 2.0) ** 2)
                if w > 0.01:
                    done += w * a
                    size += w * n
            table[ovr] = done / size
    return out


def _standout(player: Any, d: Dict[str, float], norms: dict,
              club_pm: float = 0.0) -> tuple:
    """(how many luck-sized swings he was above his level, what he did)."""
    group = _group(player)
    level = norms[group][int(max(40, min(100, round(overall(player)))))]
    if group == "G":
        sa = d["shots_against"]
        if sa < 100:
            return 0.0, "goaltending"
        level = min(0.97, max(0.80, level))
        return ((d["saves"] - sa * level)
                / (sa * level * (1.0 - level)) ** 0.5, "goaltending")
    want = max(0.8, d["games_played"] * level)
    # Two lucky bounces for a fourth-liner are not a breakthrough.
    z = (d["goals"] + d["assists"] - want) / max(2.5, want) ** 0.5
    story = ("scoring" if d["goals"] * 1.4 >= d["assists"] else "playmaking")
    if group == "D":
        # A shutdown defenceman's case is what stays out of his net.
        gp = max(1.0, d["games_played"])
        stop = (d["plus_minus"] - club_pm * gp) / (1.3 * gp ** 0.5)
        if 0.4 * z + 0.65 * stop > z:
            return 0.4 * z + 0.65 * stop, "defending"
    return z, story


def _chances(team: Any) -> Dict[Any, str]:
    """{player id: the chance he has been given} for one NHL club."""
    out: Dict[Any, str] = {}
    roster = list(getattr(team, "roster", None) or [])
    for group in ("F", "D", "G"):
        men = [p for p in roster
               if _group(p) == group
               and float(getattr(getattr(p, "stats", None),
                                 "games_played", 0) or 0) >= 1]

        def _ice(p):
            st = p.stats
            return (float(st.games_played) if group == "G" else
                    float(getattr(st, "time_on_ice", 0) or 0)
                    / max(1.0, float(st.games_played)))
        by_ice = {p.id: i for i, p in enumerate(
            sorted(men, key=_ice, reverse=True))}
        by_rating = {p.id: i for i, p in enumerate(
            sorted(men, key=overall, reverse=True))}
        big, jump = {"F": (6, 3), "D": (4, 2), "G": (1, 1)}[group]
        for p in men:
            farm = float(getattr(getattr(p, "ahl_stats", None),
                                 "games_played", 0) or 0)
            if farm > 0 and p.stats.games_played <= 45:
                out[p.id] = "call-up"
            elif (by_ice[p.id] < big
                    and by_rating[p.id] - by_ice[p.id] >= jump):
                out[p.id] = "big role"
    return out


def _raise_skills(player: Any, story: str, points: float) -> float:
    """Put ``points`` into the skills he showed. These stand apart from the
    training budget and the yearly settlement: he earned them in games."""
    import random
    cap = ceiling(player) + ATTR_CAP_TOLERANCE
    rated = set(player._ovr_attributes())
    done = 0.0
    for _ in range(int(points + random.random())):
        room = [a for a in _SKILLS_BY_STORY[story]
                if a in rated and float(getattr(player, a, 0) or 0) + 1 <= cap]
        room = room or [a for a in rated
                        if float(getattr(player, a, 0) or 0) + 1 <= cap]
        if not room or overall(player) >= ceiling(player) + 1:
            break
        a = random.choice(room)
        setattr(player, a, getattr(player, a) + 1)
        done += 1.0
    if done:
        by = _ledger(player).setdefault("by_source", {})
        by["seized_chance"] = round(
            float(by.get("seized_chance", 0) or 0) + done, 3)
    return done


# ---------------------------------------------------------------------------
# Playing above his rating
#
# Chris, 2027-01-02: a 20-year-old who scores 50 is a 50-goal scorer,
# whatever anybody thought of him. A ceiling is a guess about a player and
# his own play overrules it: the limits above are for a good month, not for
# a season. The level he is playing at is read from what others produce at
# each rating this year, with the luck in his numbers taken off, and his
# rating moves towards it while he keeps it up.
# ---------------------------------------------------------------------------
PROOF_GAMES = 20            # NHL games before a season says anything
PROOF_SHOTS = 800           # ... or shots faced
CATCH_UP = 0.15             # share of the gap closed per look, when young


def performing_at(player: Any, norms: dict) -> float:
    """The rating his season so far looks like, luck taken off. 0.0 when
    it is too early to say."""
    st = _counts(getattr(player, "stats", None))
    group = _group(player)
    if group == "G":
        sa = st["shots_against"]
        if sa < PROOF_SHOTS:
            return 0.0
        rate = st["saves"] / sa
        rate -= 1.75 * (max(0.0, rate * (1.0 - rate)) / sa) ** 0.5
    else:
        gp, pts = st["games_played"], st["goals"] + st["assists"]
        if gp < PROOF_GAMES:
            return 0.0
        rate = (pts - pts ** 0.5) / gp
    level, best = 0.0, 0.0
    for ovr in sorted(norms[group]):
        # Never easier at a higher rating, whatever a thin year says.
        best = max(best, norms[group][ovr])
        if rate < best:
            break
        level = float(ovr)
    if group == "G" and level:
        # Half of a save percentage is the team in front of him.
        start = float(moment_of(player).get("start") or overall(player))
        level = start + .5 * (level - start)
    return level


def proven(player: Any) -> float:
    """The best level he has shown over an NHL season. His ceiling is
    never below it."""
    try:
        return float(moment_of(player).get("proven", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def outgrew_his_grade(player: Any) -> bool:
    import potential_bands as pb
    return (ceiling_lift(player) >= 2.0 or proven(player) >= pb.grade_cap(
        getattr(player, "true_potential_grade", "")
        or getattr(player, "potential_grade", "") or "C") + 2.0)


def _catch_up(player: Any, m: Dict[str, Any], norms: dict, story: str,
              age: int) -> float:
    """Move him towards the level he is playing at. Returns the skill
    points he gained."""
    if age > LAST_LIFT_AGE:
        return 0.0
    level, now = performing_at(player, norms), overall(player)
    # Linemates and the power play help some men for a year. It takes more
    # to rewrite what is known about an older player.
    margin = 4.0 if age <= 23 else 5.0 if age <= 26 else 7.0
    # A good player having a great year is mostly a good player having a
    # great year. Without this a season made eleven 90s out of seven.
    margin += max(0.0, now - 80.0) / 3.0
    if level < now + margin:
        return 0.0
    m["proven"] = round(max(proven(player), level), 1)
    rate = CATCH_UP * (1.0 if age <= 23 else 0.8 if age <= 26
                       else 0.5 if age <= 29 else 0.3)
    rate *= max(0.15, min(1.0, (92.0 - now) / 13.0))
    per_point = 0.9 / max(1, len(player._ovr_attributes()))
    return _raise_skills(player, story, (level - now) * rate / per_point)


def _world_notices(player: Any, m: Dict[str, Any]) -> bool:
    """Scouts raise his grade a rung once his play has earned it."""
    import potential_bands as pb
    grade = str(getattr(player, "potential_grade", "") or "C").upper()
    if (float(m.get("lift", 0)) - float(m.get("noticed", 0) or 0) < 3.0
            and proven(player) < pb.grade_cap(grade) + 3.0):
        return False
    ladder = list(player.POTENTIAL_LADDER)
    if grade not in ladder or grade == ladder[-1] \
            or pb.grade_cap(grade) >= ceiling(player):
        return False
    player.potential_grade = ladder[ladder.index(grade) + 1]
    m["noticed"] = float(m.get("lift", 0))
    return True


def review_player(player: Any, norms: dict, chance: str = "",
                  when: str = "", club_pm: float = 0.0) -> Dict[str, Any] | None:
    """Judge his latest stretch of NHL games once it is long enough.
    Returns what happened, or None when there is nothing to tell."""
    st = getattr(player, "stats", None)
    if st is None or bool(getattr(player, "emergency_filler", False)):
        return None
    now = _counts(st)
    age = int(getattr(player, "age", 25) or 25)
    m = getattr(player, "moment", None)
    if not isinstance(m, dict):
        m = player.moment = {"lift": 0.0, "log": []}
    seen = m.get("seen")
    if not isinstance(seen, dict) or m.get("age") != age \
            or now["games_played"] < seen.get("games_played", 0):
        m.update(age=age, season_lift=0.0, season_skill=0.0, looks=0,
                 start=overall(player),
                 seen=dict.fromkeys(_COUNTS, 0.0))
        seen = m["seen"]
    d = {k: now[k] - float(seen.get(k, 0) or 0) for k in _COUNTS}
    need = (FIRST_LOOK_GAMES if chance == "call-up" and not m.get("looks")
            else STRETCH_GAMES)
    if d["games_played"] < need:
        return None
    m["seen"] = now
    m["looks"] = int(m.get("looks", 0) or 0) + 1
    z, story = _standout(player, d, norms, club_pm)
    share = _share(player, age)
    event = None
    if z >= (SEIZE_CHANCE if chance else SEIZE_ANYWAY) and share:
        size = min(2.0, 1.0 + 0.5 * (z - SEIZE_CHANCE)) * share
        before = overall(player)
        lift = max(0.0, min(1.25 * size, SEASON_LIFT - m["season_lift"],
                            CAREER_LIFT - float(m.get("lift", 0) or 0)))
        m["lift"] = round(float(m.get("lift", 0) or 0) + lift, 2)
        m["season_lift"] = round(m["season_lift"] + lift, 2)
        gained = _raise_skills(player, story, min(
            5.0 * size, SEASON_SKILL - m["season_skill"]))
        m["season_skill"] += gained
        if lift or gained:
            event = {"kind": "seized", "skill": gained,
                     "lift": round(lift, 2), "from": before,
                     "to": overall(player),
                     "noticed": _world_notices(player, m)}
    elif z <= -(SEIZE_CHANCE if chance else SEIZE_ANYWAY) and age <= 26:
        drop = min(1.25, float(m.get("lift", 0) or 0) - CAREER_DROP,
                   3.0 + m["season_lift"])
        if drop > 0:
            m["lift"] = round(float(m.get("lift", 0) or 0) - drop, 2)
            m["season_lift"] = round(m["season_lift"] - drop, 2)
            event = {"kind": "slipped", "skill": 0.0, "lift": -drop}
    before = overall(player)
    caught = _catch_up(player, m, norms, story, age)
    if caught:
        m["caught_up"] = round(float(m.get("caught_up", 0) or 0) + caught, 1)
        if event is None or event["kind"] != "seized":
            # One bad stretch doesn't undo a season like his.
            if event is not None:
                m["lift"] = round(m["lift"] - event["lift"], 2)
                m["season_lift"] = round(m["season_lift"] - event["lift"], 2)
            event = {"kind": "seized", "skill": 0.0, "lift": 0.0,
                     "from": before}
            d, chance = now, "season"
        event["skill"] += caught
        event["to"] = overall(player)
        event["noticed"] = event.get("noticed") or _world_notices(player, m)
    if event is None:
        return None
    event.update(age=age, when=str(when), chance=chance, story=story,
                 gp=int(d["games_played"]), goals=int(d["goals"]),
                 assists=int(d["assists"]), pm=int(d["plus_minus"]),
                 sv=round(d["saves"] / d["shots_against"], 3)
                 if d["shots_against"] else 0.0)
    log = m.get("log") if isinstance(m.get("log"), list) else []
    m["log"] = (log + [event])[-12:]
    return event


def review_league(league: Any, when: str = "") -> list:
    """Judge every NHL player's latest stretch. Run once a week by the
    host. Returns [(player, team, event)]."""
    clubs = [t for t in getattr(league, "teams", None) or []
             if getattr(t, "roster", None)]
    men = [p for t in clubs for p in t.roster]
    norms = league_norms(men)
    out = []
    for t in clubs:
        chances = None
        for p in t.roster:
            if not float(getattr(getattr(p, "stats", None),
                                 "games_played", 0) or 0):
                continue
            if chances is None:
                chances = _chances(t)
                back = [q.stats for q in t.roster if _is_d(q)]
                club_pm = sum(x.plus_minus for x in back) / max(
                    1, sum(x.games_played for x in back))
            event = review_player(p, norms, chances.get(p.id, ""), when,
                                  club_pm)
            if event:
                out.append((p, t, event))
    return out


def club_chances(team: Any) -> list:
    """[(player, chance, games into this stretch, games it runs, points)]
    for everyone at the club with a chance in front of him now."""
    out = []
    given = _chances(team)
    for p in getattr(team, "roster", None) or []:
        chance = given.get(p.id)
        if not chance:
            continue
        m = moment_of(p)
        fresh = (m.get("age") == getattr(p, "age", None)
                 and isinstance(m.get("seen"), dict))
        seen = m["seen"] if fresh else {}
        now = _counts(p.stats)
        gp, pts = (now["games_played"] - float(seen.get("games_played", 0)),
                   now["goals"] + now["assists"]
                   - float(seen.get("goals", 0)) - float(seen.get("assists", 0)))
        if gp < 0:
            gp, pts = now["games_played"], now["goals"] + now["assists"]
        runs = (FIRST_LOOK_GAMES if chance == "call-up"
                and not (fresh and m.get("looks")) else STRETCH_GAMES)
        out.append((p, chance, int(gp), runs, int(pts)))
    return out


def farm_lift(player: Any, score: float, gp: int, league: str) -> float:
    """A season away from the NHL that outgrew what anyone expected of him
    (``score`` is potential_bands' -1..1 read of it) lifts his ceiling too:
    the sixth-round pick who tears up another league."""
    if score < FARM_SEASON or gp < 25:
        return 0.0
    m = getattr(player, "moment", None)
    if not isinstance(m, dict):
        m = player.moment = {"lift": 0.0, "log": []}
    have = float(m.get("lift", 0) or 0)
    lift = min(4.0 * (score - FARM_SEASON) / (1.0 - FARM_SEASON) + 1.0,
               CAREER_LIFT - have)
    lift *= max(0.15, min(1.0, (92.0 - ceiling(player)) / 14.0))
    if lift <= 0:
        return 0.0
    m["lift"] = round(have + lift, 2)
    m["log"] = (list(m.get("log") or []) + [{
        "kind": "farm", "lift": round(lift, 2), "skill": 0.0,
        "age": int(getattr(player, "age", 25) or 25), "gp": int(gp),
        "league": str(league), "when": "", "chance": "", "story": ""}])[-12:]
    _world_notices(player, m)
    return lift


def moment_line(event: Dict[str, Any]) -> str:
    """What he did, in one sentence, for screens and news."""
    if event.get("kind") == "farm":
        return (f"Outgrew the {event.get('league') or 'farm'}: a season well "
                "beyond what anyone expected.")
    if event.get("story") == "goaltending":
        did = f"a {event['sv']:.3f} save percentage"
    elif event.get("story") == "defending":
        did = (f"{event['pm']:+d} with {event['goals'] + event['assists']} "
               "points")
    else:
        did = (f"{event['goals']} goal{'s' * (event['goals'] != 1)} and "
               f"{event['assists']} assist{'s' * (event['assists'] != 1)}")
    how = {"call-up": " after his call-up",
           "big role": " in a bigger role"}.get(event.get("chance"), "")
    if event.get("chance") == "season":
        return f"Outplaying everything said about him: {did} in {event['gp']} games."
    lead = "Seized his chance" if event["kind"] == "seized" and how \
        else "Forced his way up" if event["kind"] == "seized" \
        else "Couldn't take his chance" if how else "Lost his way"
    return f"{lead}: {did} in {event['gp']} games{how}."


def eos_settlement(player: Any) -> Dict[str, float]:
    """Points the EOS yearly curve must give back for texture already
    granted this season, then archive + clear the ledger.

    Called by Player.age_one_year BEFORE it rolls its own points (age
    has already incremented there, so read the ledger raw rather than
    through _ledger's age check).
    """
    led = getattr(player, "dev_ledger", None)
    pos = neg = 0.0
    work: Dict[str, float] = {}
    if isinstance(led, dict):
        work = dict(led.get("work") or {})
        pos = float(led.get("pos", 0) or 0)
        neg = float(led.get("neg", 0) or 0)
        if pos or neg:
            _archive(player, led)
    try:
        player.dev_ledger = {"season_age": getattr(player, "age", None),
                             "pos": 0.0, "neg": 0.0, "by_source": {}}
    except Exception:
        pass
    return {
        "pos_offset": max(0.0, pos - EXPECTED_TEXTURE),
        "neg_offset": max(0.0, neg - EXPECTED_TEXTURE),
        "texture_pos": pos,
        "texture_neg": neg,
        "work": work,
    }


def ledger_summary(player: Any) -> Dict[str, Any]:
    """Display-ready ledger state for the development screen."""
    led = getattr(player, "dev_ledger", None)
    if not isinstance(led, dict):
        led = {"season_age": getattr(player, "age", None), "pos": 0.0,
               "neg": 0.0, "by_source": {}}
    hist = getattr(player, "dev_ledger_history", None) or []
    return {
        "season_age": led.get("season_age"),
        "pos": round(float(led.get("pos", 0) or 0), 1),
        "neg": round(float(led.get("neg", 0) or 0), 1),
        "budget": texture_budget(getattr(player, "age", 25)),
        "ceiling": ceiling(player),
        "overall": overall(player),
        "by_source": dict(led.get("by_source") or {}),
        "history": list(hist)[-5:],
    }
