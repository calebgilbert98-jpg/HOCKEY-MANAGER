"""Season Meeting conversation helpers (pure Python, no UI toolkit).

Extracted verbatim from coach_meeting_window.py (the Tk/CTk view) so the
native Qt Season Meeting screen works in the packaged build, where
customtkinter is excluded and coach_meeting_window is not bundled
(importing it there raised / degraded to "Meeting system unavailable").
The Tk view keeps its own copies; this module is the native source.
"""
import random  # noqa: F401  (helpers take rng objects; kept for parity)

# ---------------------------------------------------------------------------
# Contract-consumption layer (sibling module: coach_season_meeting.py)
# ---------------------------------------------------------------------------

def _sibling():
    """Lazy import of the sibling contract module; None if not landed yet."""
    try:
        import coach_season_meeting as _m
        return _m
    except Exception:
        return None


_RUNGS = ["win_cup", "contend", "playoffs", "rebuild"]


def season_expectations():
    m = _sibling()
    seq = getattr(m, "SEASON_EXPECTATIONS", None) if m is not None else None
    if seq:
        return list(seq)
    return list(_RUNGS)


def expected_pace():
    m = _sibling()
    pace = getattr(m, "EXPECTED_PACE", None) if m is not None else None
    if pace:
        return dict(pace)
    try:
        from ai_gm_identity import EXPECTED_PACE as _p
        return dict(_p)
    except Exception:
        return {"win_cup": 0.650, "contend": 0.600,
                "playoffs": 0.550, "rebuild": 0.450}


def ambition_drive():
    m = _sibling()
    drv = getattr(m, "AMBITION_DRIVE", None) if m is not None else None
    if drv:
        return dict(drv)
    try:
        from ai_gm_identity import AMBITION_DRIVE as _d
        return dict(_d)
    except Exception:
        return {"stanley_cup": 1.00, "climb": 0.70, "hometown": 0.50,
                "lifer": 0.35, "developer": 0.25}


def _get_head_coach(team):
    m = _sibling()
    if m is not None:
        fn = getattr(m, "get_head_coach", None)
        if callable(fn):
            try:
                coach = fn(team)
                if coach is not None:
                    return coach
            except Exception:
                pass
    try:
        from coach_practice import head_coach_of
        return head_coach_of(team)
    except Exception:
        return None


def _expectation_from_strength(strength):
    try:
        from ai_gm_identity import expectation_from_strength as _f
        return _f(strength)
    except Exception:
        pass
    try:
        s = float(strength)
    except (TypeError, ValueError):
        s = 55.0
    if s >= 72:
        return "win_cup"
    if s >= 62:
        return "contend"
    if s >= 52:
        return "playoffs"
    return "rebuild"


def _roster_strength(team):
    try:
        from season_review import roster_strength as _f
        return float(_f(team) or 0.0)
    except Exception:
        return 0.0


def _normalize_expectation(res):
    if isinstance(res, str) and res in _RUNGS:
        return res
    if isinstance(res, dict):
        exp = res.get("expectation")
        if exp in _RUNGS:
            return exp
    return None


def coach_assessment(team, coach):
    """The coach's OWN read on the season. Sibling API first, fallback local."""
    m = _sibling()
    if m is not None:
        fn = getattr(m, "coach_season_assessment", None)
        if callable(fn):
            try:
                norm = _normalize_expectation(fn(team, coach))
                if norm:
                    return norm
            except Exception:
                pass
    # Fallback: strength-based, nudged by ambition.
    base = _expectation_from_strength(_roster_strength(team))
    ambition = (getattr(coach, "ambition", "climb") or "climb")
    i = _RUNGS.index(base)
    if ambition == "stanley_cup" and i > 0:
        i -= 1
    elif ambition == "developer" and i < len(_RUNGS) - 1:
        i += 1
    return _RUNGS[i]


def _board_expectation(app):
    try:
        board = getattr(getattr(app, "career", None), "board", None)
        exp = getattr(board, "expectation", None)
        if exp in _RUNGS:
            return exp
    except Exception:
        pass
    return None


def season_meeting_is_pending(team):
    m = _sibling()
    if m is not None:
        fn = getattr(m, "is_meeting_pending", None)
        if callable(fn):
            try:
                return bool(fn(team))
            except Exception:
                pass
    return bool(getattr(team, "season_meeting_pending", False))


def _finalize_meeting(team, mandate):
    """Completion call: store_mandate is THE sibling API (validates, applies
    trust + downstream wiring, stores the mandate, clears pending). Older
    guessed names follow; the direct write is the last resort."""
    m = _sibling()
    if m is not None:
        for fn_name in ("store_mandate", "complete_season_meeting",
                        "finalize_season_meeting", "finish_season_meeting",
                        "clear_season_meeting"):
            fn = getattr(m, fn_name, None)
            if not callable(fn):
                continue
            try:
                # The conversation UI applies each beat's situational trust
                # delta live (visible consequence), so at seal only the
                # closing handshake lands -- per_beat_applied=True.
                if fn(team, mandate, per_beat_applied=True) is not None:
                    return True
                continue        # refused: try the next way
            except TypeError:
                try:
                    fn(team, mandate)
                    return True
                except TypeError:
                    try:
                        fn(team)
                        return True
                    except Exception:
                        continue
            except Exception:
                continue
    # Fallback: write the contract's model shape directly.
    try:
        team.season_mandate = dict(mandate)
        team.season_meeting_pending = False
        return True
    except Exception:
        return False


def _meeting_reason(team) -> str:
    """The arming reason the sibling stashed in season_meeting_context."""
    try:
        ctx = getattr(team, "season_meeting_context", None) or {}
        return str(ctx.get("reason") or "")
    except Exception:
        return ""


def _identity_presets():
    try:
        from tactics import IDENTITY_PRESETS
        return dict(IDENTITY_PRESETS)
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Trust tuning -- owned by the sibling model's situational scale
# (coach_season_meeting.py). This UI renders -- never invents -- trust
# changes. ALL new tuning still needs Chris's approval before push.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------

_EXPECT_LABELS = {
    "win_cup":  ("Win the Cup", "Nothing less."),
    "contend":  ("Contend", "We're in the mix."),
    "playoffs": ("Make the playoffs", "Then see what happens."),
    "rebuild":  ("Rebuild", "Develop, and live with the losses."),
}

_ROOKIE_LABELS = {
    "heavy":     ("Heavy minutes", "Top-six / top-four, mistakes included."),
    "earned":    ("Earned ice", "Win it in camp, keep it with your play."),
    "sheltered": ("Sheltered", "Third line, protected starts, no drowning."),
    "none":      ("AHL year", "Nobody's rushed. They marinate."),
}

_AMBITION_LABELS = {
    "stanley_cup": "Cup-or-bust",
    "climb": "On the climb",
    "developer": "Developer",
    "hometown": "Hometown guy",
    "lifer": "Lifer",
}


# ---------------------------------------------------------------------------
# Coach archetype helpers
# ---------------------------------------------------------------------------

def _num(v, default=50.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _control(coach):
    return _num(getattr(coach, "control_need", 50), 50.0)


def _drive(coach):
    return ambition_drive().get(getattr(coach, "ambition", "climb") or "climb", 0.5)


def _youngsters(coach):
    return _num(getattr(coach, "working_with_youngsters", 50), 50.0)


def _ambition(coach):
    return (getattr(coach, "ambition", "climb") or "climb")


def _is_authoritarian(coach):
    return _control(coach) >= 75


def _is_collaborative(coach):
    return _control(coach) <= 40


def _mtrust(name, *args):
    """Call a trust component on the sibling model; None if unavailable.

    The sibling (coach_season_meeting.py) owns the one situational trust
    scale used by the conversation UI, the AI resolution path, and the
    carousel. The UI only ever renders what the model computes.
    """
    m = _sibling()
    if m is None:
        return None
    fn = getattr(m, name, None)
    if not callable(fn):
        return None
    try:
        return fn(*args)
    except Exception:
        return None


def _is_first_chair(coach):
    return bool(getattr(coach, "first_nhl_chair", False))


def _is_developer(coach):
    return _ambition(coach) == "developer" or _youngsters(coach) >= 75


def _is_loyal(coach):
    return _ambition(coach) in ("lifer", "hometown")


def _is_win_now_ambitious(coach):
    return _ambition(coach) == "stanley_cup" or (
        _ambition(coach) == "climb" and _drive(coach) >= 0.7)


def _coach_name(coach):
    name = getattr(coach, "full_name", "") or ""
    if name and not callable(name):
        return name
    else:
        first = getattr(coach, "first_name", "") or ""
        last = getattr(coach, "last_name", "") or ""
        return (first + " " + last).strip() or "Coach"


def _coach_role(coach):
    try:
        role = getattr(coach, "role", None)
        return str(getattr(role, "value", role) or "Head Coach")
    except Exception:
        return "Head Coach"


def _personality_chips(coach):
    """Short human reads for the header: (label, value) pairs."""
    chips = []
    chips.append(("Ambition", _AMBITION_LABELS.get(_ambition(coach), "Climb")))
    c = _control(coach)
    chips.append(("Style", "Authoritarian" if c >= 75 else
                  "Collaborative" if c <= 40 else "Balanced"))
    chips.append(("Tendency", {"attack": "Attack-first",
                               "defense": "Defence-first"}.get(
                                   _coach_style(coach), "Balanced")))
    y = _youngsters(coach)
    chips.append(("Youth", "Trusts kids" if y >= 70 else
                  "Veterans-first" if y <= 35 else "Measured"))
    morale = _num(getattr(coach, "morale", 60), 60.0)
    chips.append(("Mood", "Upbeat" if morale >= 70 else
                  "Grumbling" if morale <= 40 else "Steady"))
    if _is_first_chair(coach):
        chips.append(("Note", "First NHL chair"))
    return chips


def _coach_style(coach):
    atk = _num(getattr(coach, "attacking_coaching", 50), 50.0)
    dfn = _num(getattr(coach, "defensive_coaching", 50), 50.0)
    if atk >= dfn + 12:
        return "attack"
    if dfn >= atk + 12:
        return "defense"
    return "balanced"


_PRESET_STYLE = {
    "chaos_pressure": "attack",
    "stranglehold": "defense",
    "hybrid_transition": "balanced",
}


def _trust_text(delta):
    return f"Trust {delta:+d}"


# ---------------------------------------------------------------------------
# Coach voice -- template pools, personality-weighted.
# (Question/answer dict style mirrors manager_career.build_prematch_presser.)
# ---------------------------------------------------------------------------

def _pick(rng, pool):
    return rng.choice(pool) if pool else ""


def _opening_line(coach, rng, reason=""):
    if _is_authoritarian(coach):
        pool = [
            "Sit down. Let's get one thing straight before camp: I coach to win. Tell me that's still the job.",
            "Close the door. I've got a room full of players asking me what this season is -- I'd rather hear it from you.",
            "No speeches. Tell me what you expect, and I'll tell you if I can coach it.",
        ]
    elif _is_collaborative(coach):
        pool = [
            "Appreciate you doing this. I'd rather hear the plan from you than read it in the papers.",
            "Good -- let's get aligned before camp. Nothing worse than a room hearing two different plans.",
            "Coffee's on me. Talk to me about the year you have in mind.",
        ]
    elif _is_developer(coach):
        pool = [
            "Good -- let's talk about the kids too, not just the standings. Both matter to me.",
            "Before we start: whatever the target is, I want the young ones part of it. Deal?",
        ]
    else:
        pool = [
            "Close the door. Before camp opens, I need to know what this season is actually about.",
            "Alright -- the room looks to me, I look to you. What's the plan?",
        ]
    if _is_first_chair(coach):
        pool = pool + [
            "Thanks for this. You gave me this chair -- I want to make sure I'm building what you pictured.",
        ]
    morale = _num(getattr(coach, "morale", 60), 60.0)
    if morale <= 40:
        pool = pool + ["Let's get this over with. What's the plan?"]
    if reason == "new_coach":
        pool = pool + [
            "New chair, new season. Tell me what you expect, and I'll tell you if I can coach it.",
            "First sit-down in this office. I want to hear the plan from you, straight.",
        ]
    elif reason == "fantasy_draft":
        pool = pool + [
            "Fresh roster, blank slate. Tell me what this season is about.",
        ]
    return _pick(rng, pool)

# ---------------------------------------------------------------------------
# Beat: season expectations
# ---------------------------------------------------------------------------

def expectation_options(team, board_exp):
    """The plausible rungs, from roster strength + the board's mandate.

    Rule: spread around the roster-based rung (one above, two below). The
    board's rung joins the menu only if it is at-or-below what the roster
    earns -- patience is always legitimate, ambition the roster can't cash
    is not. 'win_cup' is only ever on the menu when the roster itself says
    win_cup: never offer a Cup mandate to a 50-strength roster.
    """
    base = _expectation_from_strength(_roster_strength(team))
    offered = []

    def spread(rung):
        out = []
        i = _RUNGS.index(rung)
        if i > 0:
            out.append(_RUNGS[i - 1])
        out.append(rung)
        out.extend(_RUNGS[i + 1:i + 3])
        return out

    for rung in spread(base):
        # Win-the-Cup gate: the roster must earn it on the menu.
        if rung == "win_cup" and base != "win_cup":
            continue
        if rung not in offered:
            offered.append(rung)
    # The board's mandate joins the menu only if it is at-or-below what the
    # roster earns (patience is always a legitimate choice; ambition the
    # roster can't cash is not).
    if board_exp in _RUNGS and board_exp not in offered:
        if _RUNGS.index(board_exp) >= _RUNGS.index(base):
            offered.append(board_exp)
    order = {r: i for i, r in enumerate(_RUNGS)}
    return sorted(offered, key=lambda r: order[r])


def _expectation_reaction(team, coach, chosen, assessed, rng):
    """(coach_text, trust_delta, note, misaligned).

    The trust delta comes from the sibling's situational scale
    (trust_expectation_delta): the ask measured against what the roster
    earns AND the coach's own read. The tone it returns selects the voice;
    personality flavors the lines.
    """
    res = _mtrust("trust_expectation_delta", team, coach, chosen, assessed)
    delta, tone, note, misaligned = res if res else (0, "neutral", "", False)
    cup_ish = chosen in ("win_cup", "cup")
    contend_ish = chosen in ("contend", "contender")

    if tone == "tank_refusal":
        text = _pick(rng, [
            "I can't coach a tank. You want to lose games on purpose, you'll need a different bench boss.",
            "Rebuild? I don't do losing seasons. Find someone who does.",
        ])
    elif tone in ("aligned_grounded", "aligned_shared"):
        if _is_first_chair(coach):
            text = _pick(rng, [
                "That's the season I pictured when you hired me. I'm in.",
                "Good -- that's exactly how I read this group. We're aligned.",
            ])
        elif _is_developer(coach) and chosen == "rebuild":
            text = _pick(rng, [
                "Good. No pretending. We develop, we teach, and the wins come when they're ready.",
                "Honest plan. The kids will feel the patience -- that's when they grow.",
            ])
        elif _is_win_now_ambitious(coach) and (cup_ish or contend_ish):
            text = _pick(rng, [
                "Now you're speaking my language. Give me a healthy room and I'll give you June hockey.",
                "That's why I'm here. Say it to the room too -- they'll run through a wall.",
            ])
        else:
            text = _pick(rng, [
                "Alright. Then everything we do this year serves that. I can coach that.",
                "Clear target. I'll build the whole year around it.",
                "Good -- one plan, no mixed messages. The room will appreciate that.",
            ])
    elif tone == "above_welcomed":
        text = _pick(rng, [
            "You don't have to sell me. I've been waiting for someone to say it out loud.",
            "Bigger than I had it -- good. I'd rather chase something than protect something.",
        ])
    elif tone == "above_developer_worry":
        text = _pick(rng, [
            "Higher than my read. Just ... don't let the chase cost us the kids' development.",
            "Ambitious. I'll coach to win -- but I'm not burying a prospect to steal a point in November.",
        ])
    elif tone in ("above_defer", "honest_defer", "patient_defer"):
        text = _pick(rng, [
            "If that's what you believe, I believe it. I'll coach like it.",
            "You gave me this chair. I'll coach whatever season you ask me to.",
        ])
    elif tone == "above_pragmatic":
        text = _pick(rng, [
            "Ambitious. ...Alright, I'll find a way. But the room needs to hear it from you too.",
            "Higher than I had it. Fine -- I'd rather aim up. Just don't move the goalposts in January.",
        ])
    elif tone == "above_delusional":
        if _is_authoritarian(coach):
            text = _pick(rng, [
                "Careful. Don't hand me a target I can't hit and then act surprised in March.",
                "Ambitious. Just remember who has to stand in front of the room and sell it.",
            ])
        else:
            text = _pick(rng, [
                "That's ... a big ask for this group. I'll coach it -- but I'm telling you now, it's a stretch.",
                "Higher than the roster says. Alright -- but when it gets hard in January, this was your call.",
            ])
    elif tone == "honest_developer":
        text = _pick(rng, [
            "Honestly? Good. I'd rather build it right than fake it for a year.",
            "Patience is a plan. The kids get real minutes and nobody panics in November.",
        ])
    elif tone in ("honest_pushback", "patient_pushback"):
        text = _pick(rng, [
            "Lower than I'd like. ...Fine -- but I coach to win every night regardless.",
            "Not the season I pictured. I'll coach hard -- just don't ask me to lose on purpose.",
        ])
    elif tone in ("honest_loyal", "patient_loyal"):
        text = _pick(rng, [
            "Whatever the plan is, I'm with you. We'll make it work.",
            "Not the fun answer, but it's an honest one. I'm in.",
        ])
    elif tone in ("honest_reluctant", "patient_reluctant"):
        text = _pick(rng, [
            "Not what I hoped. But I'll coach the team in front of me.",
            "Lower than my read. I'll adjust -- just don't expect me to smile about it in October.",
        ])
    elif tone == "patient_developer":
        text = _pick(rng, [
            "A step back from my read -- but patience is a plan I understand.",
            "Lower than I had it. The kids get room, at least.",
        ])
    elif tone == "correcting_delusion":
        text = _pick(rng, [
            "...You really think we're that far off? ...Fine. Your read, your call.",
            "I had us higher. But you've seen the same roster I have -- I'll trust your eyes.",
        ])
    else:
        text = _pick(rng, [
            "Alright. I'll coach the team in front of me.",
            "Noted. Let's get to camp.",
        ])
    return text, delta, note, misaligned
# Beat: rookie playing time
# ---------------------------------------------------------------------------

def _rookie_reaction(team, coach, stance, expectation, rng):
    """(coach_text, trust_delta, note).

    Situational via the sibling's trust_rookie_delta: heavy minutes land
    differently on a young core than on a veteran win-now room.
    """
    res = _mtrust("trust_rookie_delta", team, coach, stance, expectation)
    delta, tone, note = res if res else (0, "neutral", "")
    if tone == "heavy_natural":
        if _is_developer(coach):
            text = _pick(rng, [
                "That's why I'm here. Give me the kids -- I'll make players out of them.",
                "Heavy minutes, real mistakes, real growth. This is how you build a core.",
            ])
        else:
            text = _pick(rng, [
                "Music to my ears. You don't develop a player with six minutes a night.",
                "Good. Sink-or-swim is how you find out who's real.",
            ])
    elif tone == "heavy_conflict":
        text = _pick(rng, [
            "You want me to win with teenagers learning on the job? That's how you ruin a kid AND a season.",
            "Heavy minutes for kids who aren't ready -- the room will eat them alive.",
        ])
    elif tone == "heavy_mixed":
        text = _pick(rng, [
            "Bold. I'll play them -- but I won't protect them from the consequences.",
            "Alright. They get rope. What they do with it is on them.",
        ])
    elif tone == "earned":
        text = _pick(rng, [
            "Earn it in camp, keep it with play. That's how a room stays honest.",
            "Perfect. The kids respect it more when nobody hands them anything.",
            "Fair. Ice time is earned -- that's a message the whole room understands.",
        ])
    elif tone == "sheltered":
        text = _pick(rng, [
            "Protected minutes, real minutes. I can work with that.",
            "Third line, soft starts. They'll learn without drowning.",
        ])
    elif tone == "none_developer":
        text = _pick(rng, [
            "None? ...Alright, your call. But a kid rotting in the AHL doesn't develop either.",
            "I hope you know what you're shelving. Some of these kids are ready.",
        ])
    elif tone == "none_waste":
        text = _pick(rng, [
            "AHL year for all of them? We've got kids who could help now.",
            "No rush -- but don't let them rot down there either.",
        ])
    elif tone == "none_patient":
        text = _pick(rng, [
            "Good. They'll be better for the wait.",
            "Patience. The AHL exists for a reason.",
        ])
    else:
        text = _pick(rng, [
            "AHL year for all of them. Fine -- your prospects, your timeline.",
            "No rush. When they come up, they'll be ready.",
        ])
    return text, delta, note
# Beat: tactical approach
# ---------------------------------------------------------------------------

def _tactics_reaction(team, coach, preset_key, rng):
    """(coach_text, trust_delta, note).

    Situational via the sibling's trust_tactics_delta: the system is
    measured against the coach's philosophy -- fit, adjacent, or clash.
    """
    res = _mtrust("trust_tactics_delta", team, coach, preset_key)
    delta, tone, note = res if res else (0, "neutral", "")
    presets = _identity_presets()
    pname = presets.get(preset_key, {}).get("name", preset_key)
    if tone == "tactics_fit":
        text = _pick(rng, [
            "That suits us. The room buys in when the system fits the skates -- %s fits ours." % pname,
            "Now you're thinking like a coach. That's our game.",
            "Sound hockey. No gimmicks -- I like it.",
        ])
    elif tone == "tactics_adjacent":
        text = _pick(rng, [
            "Not my first choice, but I'll make it work. I'll find our version of it.",
            "I'll adapt -- that's the job. Give me camp and I'll install it right.",
        ])
    elif tone == "tactics_clash":
        text = _pick(rng, [
            "That's not how I coach. I'll run it -- but you're asking a cover band to play jazz.",
            "%s? Fine. But don't be surprised when I coach my instincts in a tie game." % pname,
        ])
    elif tone == "tactics_clash_soft":
        text = _pick(rng, [
            "Not natural for me, but I'll bend. Give me camp.",
            "I'll adapt -- that's the job.",
        ])
    else:
        text = _pick(rng, [
            "Alright. Let's get to work.",
            "Noted. We'll install it in camp.",
        ])
    return text, delta, note
# Beats: lines ownership / tactics ownership
# ---------------------------------------------------------------------------

def _lines_reaction(team, coach, owner, rng):
    """(coach_text, trust_delta, note).

    Situational via the sibling's trust_ownership_delta: taking the
    lineup stings on a sliding scale of the coach's control_need.
    """
    res = _mtrust("trust_ownership_delta", coach, owner, "lines")
    delta, tone, note = res if res else (0, "neutral", "")
    if tone == "keep":
        if _is_authoritarian(coach):
            text = _pick(rng, [
                "Good. The bench is mine -- that's the deal.",
                "Damn right. You hired a coach, let him coach the bench.",
            ])
        elif _is_collaborative(coach):
            text = _pick(rng, [
                "I appreciate the trust. I won't waste it.",
                "Thank you. The room responds when the lines come from the bench.",
            ])
        else:
            text = _pick(rng, [
                "Good. I'll own the results.",
                "The lineup's mine -- and so is the accountability.",
            ])
    elif tone == "take_defer":
        text = _pick(rng, [
            "Your team, your lines. I'll coach them hard.",
            "Fair -- you built this roster. I'll make your lines work.",
        ])
    elif _is_authoritarian(coach):
        text = _pick(rng, [
            "So I'm a substitute teacher now? ...Fine. But when the power play dries up, that's your lineup, not mine.",
            "You set the lines, you own the lines. Remember that in February.",
        ])
    elif _is_collaborative(coach):
        text = _pick(rng, [
            "Alright -- I'll make your lines work. Just keep me in the loop.",
            "Fine. Clear direction beats a tug-of-war.",
        ])
    else:
        text = _pick(rng, [
            "Your call. I'll coach whoever's on the sheet.",
            "Not my preference, but I'll make it work.",
        ])
    return text, delta, note
def _tactics_owner_reaction(team, coach, owner, rng):
    """(coach_text, trust_delta, note).

    Situational via the sibling's trust_ownership_delta: taking the
    whiteboard stings on a sliding scale of the coach's control_need.
    """
    res = _mtrust("trust_ownership_delta", coach, owner, "tactics")
    delta, tone, note = res if res else (0, "neutral", "")
    if tone == "keep":
        if _is_authoritarian(coach):
            text = _pick(rng, [
                "Good -- you hired a coach, let him coach.",
                "My systems, my adjustments. That's the job.",
            ])
        elif _is_collaborative(coach):
            text = _pick(rng, [
                "Thank you. I'll keep you posted on every adjustment.",
                "I appreciate it. You'll see everything I'm thinking -- no black box.",
            ])
        else:
            text = _pick(rng, [
                "Good. That's my craft.",
                "The whiteboard's mine. I'll own what it produces.",
            ])
    elif tone == "take_defer":
        text = _pick(rng, [
            "I'll study it until it's mine.",
            "Your system -- I'll learn it cold and coach it like I drew it up.",
        ])
    elif _is_authoritarian(coach):
        text = _pick(rng, [
            "You want to coach from the press box? ...I'll run your system. But systems don't adjust themselves in the second intermission.",
            "Fine. Your system. When it breaks down in March, we'll see whose adjustments save us.",
        ])
    elif _is_collaborative(coach):
        text = _pick(rng, [
            "Fine. Clear direction beats no direction.",
            "Alright -- one system, no mixed signals. I can work with that.",
        ])
    else:
        text = _pick(rng, [
            "Not how I'd draw it up, but I'll execute.",
            "Your system. I'll coach it straight.",
        ])
    return text, delta, note
# Beat: the deployer (conditional -- GM took BOTH lines and tactics)
# ---------------------------------------------------------------------------

_DEPLOYER_OPTIONS = [
    ("reassure",
     "Reassure him",
     "You're still the voice in the room. Systems don't talk -- I need your feel for the game."),
    ("expectations",
     "Set expectations",
     "That's the job this year. Execute the plan and we'll be fine."),
    ("demand",
     "Demand buy-in",
     "I need you all in. Half-hearted doesn't win in March."),
]


def _deployer_reaction(team, coach, choice, rng):
    """(coach_text, trust_delta, note, deployer_note, misaligned).

    Situational via the sibling's trust_deployer_delta: reassurance lands
    warmly (grudgingly with an authoritarian); demanding buy-in bristles
    a proud coach but rallies a loyal or rookie one.
    """
    res = _mtrust("trust_deployer_delta", coach, choice)
    delta, tone, note, misaligned = res if res else (0, "neutral", "", False)
    if choice == "reassure":
        deployer_note = ("GM reassured the coach: still the voice in the room; "
                         "deploying the GM's vision with his own feel for the game.")
    elif choice == "expectations":
        deployer_note = ("GM set expectations: the coach deploys the plan as drawn; "
                         "execution is the job this year.")
    else:
        deployer_note = ("GM demanded full buy-in: the coach deploys the vision "
                         "all-in, or not at all.")
    if tone == "deployer_reassure_grudging":
        text = _pick(rng, [
            "...Alright. I can coach inside a structure -- as long as it's not a cage.",
            "The voice in the room. ...Fine. Hold me to that.",
        ])
    elif tone in ("deployer_reassure_warm", "deployer_reassure"):
        if _is_collaborative(coach):
            text = _pick(rng, [
                "That means something, hearing you say it. We're good.",
                "Good. Then we're partners, not a hierarchy. I can do that.",
            ])
        else:
            text = _pick(rng, [
                "Fair enough. Let's go to work.",
                "Alright. My voice, your system. Let's see what it does.",
            ])
    elif tone == "deployer_expect_cold":
        text = _pick(rng, [
            "Understood.",
            "...Understood.",
        ])
    elif tone == "deployer_expect":
        text = _pick(rng, [
            "Clear is clear. I'll execute.",
            "No ambiguity -- I respect that, even if I don't love it.",
        ])
    elif tone == "deployer_demand_bristle":
        text = _pick(rng, [
            "Careful. I didn't take this job to be a puppet.",
            "All in? I don't do half-measures -- but I don't take ultimatums either.",
        ])
    elif tone == "deployer_demand_loyal":
        text = _pick(rng, [
            "You have me. All in.",
            "I'm here because you believed in me. I'm in.",
        ])
    else:
        text = _pick(rng, [
            "Fine. All in.",
            "...Alright. You want all in, you get all in.",
        ])
    return text, delta, note, deployer_note, misaligned
def coach_opinion(team, coach, stage, assessed):
    """What he says when you ask him first. Costs nothing and tells you
    how he would like you to answer."""
    if stage == "expectations":
        return {
            "win_cup": "I think we can win it. All of it. I wouldn't say "
                       "that if I didn't mean it.",
            "contend": "We belong with the good teams. Get us healthy and "
                       "we're in the mix.",
            "playoffs": "We're a playoff team if we do our jobs. Past that, "
                        "I'd be guessing.",
            "rebuild": "Honestly? We're not close. I'd rather teach this "
                       "year than pretend.",
        }.get(assessed, "Hard to say before I've seen them skate together.")
    if stage == "rookies":
        kids = _youngsters(coach)
        if kids >= 70:
            return "Play them. You learn more in ten bad shifts than a year "\
                   "in the minors."
        if kids <= 35:
            return "I trust the men I know. Kids cost you games in this "\
                   "league."
        return "If a kid wins the job, it's his. I won't hand it to him."
    if stage == "tactics":
        return {"attack": "Let me attack. I'm at my best when we go at "
                          "people.",
                "defense": "Keep the puck out first. I can teach any group "
                           "to defend.",
                }.get(_coach_style(coach), "I can coach most things. Just "
                      "don't ask for something this group can't skate.")
    return ""


def _closing_line(coach, aligned, rng):
    if aligned:
        pool = [
            "We've got a plan. Now let's go coach a hockey team.",
            "One plan, one room. See you at camp.",
            "Good talk. The rest happens on the ice.",
        ]
    else:
        pool = [
            "We've got your plan. I'll coach it -- but don't mistake obedience for agreement.",
            "It's your call. I'll be professional -- just don't ask me to pretend I agreed.",
            "We'll do it your way. History will judge the rest.",
        ]
    return _pick(rng, pool)


# ---------------------------------------------------------------------------
# Mandate assembly
# ---------------------------------------------------------------------------

def build_mandate(team, draft, season_label):
    """Assemble the contract's mandate dict from the finished draft.

    ``aligned`` uses the sibling's canonical rule (expectation ==
    coach_assessment); store_mandate derives the same value on completion.
    """
    ch = draft.get("choices", {})
    exp = ch.get("expectation")
    assessed = draft.get("coach_assessment")
    return {
        "season": season_label,
        "expectation": exp,
        "coach_assessment": assessed,
        "aligned": bool(exp) and exp == assessed,
        "rookie_stance": ch.get("rookie_stance"),
        "tactical_approach": ch.get("tactical_approach"),
        "lines_owner": ch.get("lines_owner"),
        "tactics_owner": ch.get("tactics_owner"),
        "deployer_choice": draft.get("deployer_choice"),  # None unless the deployer beat ran
        "deployer_notes": draft.get("deployer_note", ""),
        "meeting_done": True,
    }


def mandate_summary_lines(mandate, presets):
    """What you two agreed, in plain words."""
    exp = mandate.get("expectation")
    lines = [f"Goal: {_EXPECT_LABELS.get(exp, (exp, ''))[0]}"]
    assessed = mandate.get("coach_assessment")
    if assessed and assessed != exp:
        lines.append("He sees it differently: "
                     f"{_EXPECT_LABELS.get(assessed, (assessed, ''))[0]}")
    stance = mandate.get("rookie_stance")
    if stance:
        lines.append("Rookies: "
                     f"{_ROOKIE_LABELS.get(stance, (stance, ''))[0]}")
    tap = mandate.get("tactical_approach")
    if tap:
        lines.append(f"Style: {presets.get(tap, {}).get('name', tap)}")
    for key, word in (("lines_owner", "Lines"), ("tactics_owner", "Tactics")):
        if mandate.get(key):
            lines.append(f"{word}: {'you' if mandate[key] == 'gm' else 'him'}")
    said = {"reassure": "You told him he is still the voice in the room",
            "expectations": "You told him to run the plan as drawn",
            "demand": "You told him you need him all in",
            }.get(mandate.get("deployer_choice"))
    if said:
        lines.append(said)
    return lines


def apply_trust_delta(coach, delta):
    """Move gm_trust (read/write the existing field), clamped 0-100."""
    try:
        cur = _num(getattr(coach, "gm_trust", 70), 70.0)
        setattr(coach, "gm_trust", max(0.0, min(100.0, cur + delta)))
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Visual constants
