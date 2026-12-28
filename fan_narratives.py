# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Fan-driven narratives — Bucket 5 (Muck 2026-10-02).

Wires fan sentiment into the story ecosystem. When fans are furious, the
media talks about firing the coach. When they're ecstatic, it's Cup parade
talk. Fan mood shapes narratives, media tone, and (subtly) gameplay.

Design principles:
- Additive only: never replaces existing narrative logic, only adds fan-driven stories
- Never raises: all functions try/except guarded
- Subtle effects: fan sentiment nudges, never dictates
- Cross-season memory: Cup wins buy goodwill; losing decades breed cynicism
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from fan_sentiment import get_fan_sentiment, sentiment_label
except Exception:
    def get_fan_sentiment(team: Any, current_date: Any = None) -> float:  # type: ignore
        return 60.0

    def sentiment_label(value: float) -> str:  # type: ignore
        return "Content"


# ---------------------------------------------------------------------------
# Sentiment tiers (aligned with fan_sentiment.sentiment_label)
# ---------------------------------------------------------------------------

TIER_ECSTATIC = "ecstatic"      # 85+
TIER_HAPPY = "happy"            # 70-84
TIER_CONTENT = "content"        # 55-69
TIER_RESTLESS = "restless"      # 40-54
TIER_ANGRY = "angry"            # 25-39
TIER_FURIOUS = "furious"        # 0-24


def sentiment_tier(value: float) -> str:
    """Map 0-100 sentiment to a narrative tier."""
    try:
        v = float(value)
    except Exception:
        return TIER_CONTENT
    if v >= 85:
        return TIER_ECSTATIC
    if v >= 70:
        return TIER_HAPPY
    if v >= 55:
        return TIER_CONTENT
    if v >= 40:
        return TIER_RESTLESS
    if v >= 25:
        return TIER_ANGRY
    return TIER_FURIOUS


# ---------------------------------------------------------------------------
# Fan-driven narrative generation
# ---------------------------------------------------------------------------

def _team_name(team: Any) -> str:
    try:
        return str(getattr(team, "name", getattr(team, "city", "the team")))
    except Exception:
        return "the team"


def _coach_name(team: Any) -> str:
    try:
        coach = getattr(team, "head_coach", None)
        if coach:
            return str(getattr(coach, "name", getattr(coach, "full_name", "the coach")))
    except Exception:
        pass
    return "the coach"


def generate_fan_narrative(team: Any, current_date: Any = None) -> Optional[Dict[str, Any]]:
    """Generate a fan-driven narrative based on current sentiment.

    Returns a narrative dict (or None) suitable for the narrative ledger /
    media system. Never raises.
    """
    try:
        sentiment = get_fan_sentiment(team, current_date)
        tier = sentiment_tier(sentiment)
        tname = _team_name(team)
        cname = _coach_name(team)

        if tier == TIER_FURIOUS:
            return {
                "kind": "fan_unrest",
                "tier": tier,
                "headline": f"{tname} fans demand change: 'Fire {cname}' chants ring out",
                "body": (f"The fanbase has reached a breaking point. Boos cascade down "
                        f"with every mistake, and social media is ablaze with calls for "
                        f"{cname}'s job. The building feels toxic."),
                "weight": 75,
                "audience": "fans",
            }
        elif tier == TIER_ANGRY:
            return {
                "kind": "fan_unrest",
                "tier": tier,
                "headline": f"Restless in {tname}: fans growing impatient",
                "body": (f"Grumbling in the stands is getting louder. {tname} supporters "
                        f"are questioning the direction, and patience is wearing thin."),
                "weight": 50,
                "audience": "fans",
            }
        elif tier == TIER_ECSTATIC:
            return {
                "kind": "fan_buzz",
                "tier": tier,
                "headline": f"{tname} fever: Cup parade routes being discussed",
                "body": (f"The building is electric every night. {tname} fans are dreaming "
                        f"big, and the buzz around this team is palpable. Sellout crowds "
                        f"are the norm."),
                "weight": 70,
                "audience": "fans",
            }
        elif tier == TIER_HAPPY:
            return {
                "kind": "fan_buzz",
                "tier": tier,
                "headline": f"{tname} fans riding high",
                "body": (f"Good vibes in {tname}. The fanbase is behind this team, "
                        f"and the building has real energy."),
                "weight": 40,
                "audience": "fans",
            }
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Media tone shifts
# ---------------------------------------------------------------------------

def media_tone_for_sentiment(team: Any, current_date: Any = None) -> str:
    """Return a media tone modifier based on fan sentiment.

    Used by the media system to shift headline tone. Never raises.
    Returns: "hostile" | "critical" | "neutral" | "warm" | "glowing"
    """
    try:
        sentiment = get_fan_sentiment(team, current_date)
        tier = sentiment_tier(sentiment)
        return {
            TIER_FURIOUS: "hostile",
            TIER_ANGRY: "critical",
            TIER_RESTLESS: "neutral",
            TIER_CONTENT: "neutral",
            TIER_HAPPY: "warm",
            TIER_ECSTATIC: "glowing",
        }.get(tier, "neutral")
    except Exception:
        return "neutral"


# ---------------------------------------------------------------------------
# Subtle gameplay effects
# ---------------------------------------------------------------------------

def _memory_sentiment(team: Any, current_date: Any = None) -> float:
    """Fan sentiment with cross-season memory applied.

    A Cup winner's goodwill keeps the building loud longer; a decade of
    losing keeps it quiet. Falls back to the base reading when the
    memory module is unavailable. Never raises.
    """
    try:
        from fan_sentiment import get_fan_sentiment_with_memory as _mem
        return float(_mem(team, current_date))
    except Exception:
        try:
            return float(get_fan_sentiment(team, current_date))
        except Exception:
            return 60.0


def crowd_energy_mult(team: Any, current_date: Any = None) -> float:
    """Home crowd energy multiplier from fan sentiment.

    Subtle: 0.92 (furious) to 1.08 (ecstatic). Never dictates outcomes.
    Memory-aware: a defending champion's crowd stays loud; a long
    suffering fanbase stays quiet. Never raises.
    """
    try:
        sentiment = _memory_sentiment(team, current_date)
        # Map 0-100 to 0.92-1.08
        return 0.92 + (sentiment / 100.0) * 0.16
    except Exception:
        return 1.0


def board_pressure(team: Any, current_date: Any = None) -> float:
    """Board pressure on GM/coach from fan sentiment.

    0.0 (ecstatic fans, no pressure) to 1.0 (furious fans, hot seat).
    Feeds GM job security calculations. Memory-aware: goodwill buys
    patience, sustained losing erodes it faster. Never raises.
    """
    try:
        sentiment = _memory_sentiment(team, current_date)
        # Invert: low sentiment = high pressure
        return max(0.0, min(1.0, (70.0 - sentiment) / 70.0))
    except Exception:
        return 0.0


def fa_appeal_mult(team: Any, current_date: Any = None) -> float:
    """Free agent appeal modifier from fan sentiment.

    Players want to play for happy fanbases. Subtle: 0.95 to 1.05.
    Memory-aware: a franchise with buzz attracts; a toxic market
    repels. Never raises.
    """
    try:
        sentiment = _memory_sentiment(team, current_date)
        return 0.95 + (sentiment / 100.0) * 0.10
    except Exception:
        return 1.0


def fanbase_crowd_layer(home_mult: float, home_team: Any,
                        current_date: Any = None) -> float:
    """Persistent fanbase engagement layer for the home crowd multiplier.

    One decision, two fidelities: both sims call this on the home
    crowd mult from crowd_effects(). Tonight's crowd (energy/mood from
    pregame_crowd) is the weather; this is the climate -- the slow
    stock of how the fanbase feels about its team, with cross-season
    memory. Bounded [0.90, 1.10] on the combined value; never dictates.
    Never raises.
    """
    try:
        _m = crowd_energy_mult(home_team, current_date)
        return max(0.90, min(1.10, float(home_mult) * _m))
    except Exception:
        try:
            return float(home_mult)
        except Exception:
            return 1.0


# ---------------------------------------------------------------------------
# Cross-season memory
# ---------------------------------------------------------------------------

def apply_season_memory(team: Any, won_cup: bool = False,
                       made_playoffs: bool = False) -> None:
    """Apply cross-season fanbase memory. Called at season end.

    - Cup win: sets a goodwill buffer that decays slowly over ~3 seasons
    - Missing playoffs: adds a cynicism marker
    - Decade of losing (tracked via consecutive losing seasons): deep cynicism

    Never raises.
    """
    try:
        # Goodwill from Cup wins (decays over seasons)
        if won_cup:
            team.fan_goodwill_seasons = 3
        else:
            gw = int(getattr(team, "fan_goodwill_seasons", 0) or 0)
            team.fan_goodwill_seasons = max(0, gw - 1)

        # Track consecutive losing seasons for deep cynicism
        if not made_playoffs:
            losing = int(getattr(team, "fan_losing_streak", 0) or 0)
            team.fan_losing_streak = losing + 1
        else:
            team.fan_losing_streak = 0
    except Exception:
        pass


def goodwill_sentiment_floor(team: Any) -> float:
    """Minimum sentiment floor from Cup goodwill.

    A recent Cup win prevents sentiment from fully collapsing —
    fans remember. Never raises.
    """
    try:
        gw = int(getattr(team, "fan_goodwill_seasons", 0) or 0)
        if gw >= 3:
            return 45.0  # Fresh champs: fans stay patient
        elif gw >= 2:
            return 38.0
        elif gw >= 1:
            return 32.0
    except Exception:
        pass
    return 0.0


def cynicism_sentiment_ceiling(team: Any) -> float:
    """Maximum sentiment ceiling from sustained losing.

    A decade of futility breeds cynicism — even winning streaks don't
    fully electrify a beaten-down fanbase. Never raises.
    """
    try:
        losing = int(getattr(team, "fan_losing_streak", 0) or 0)
        if losing >= 8:
            return 70.0  # Deep cynicism: can't reach ecstatic
        elif losing >= 5:
            return 78.0
        elif losing >= 3:
            return 85.0
    except Exception:
        pass
    return 100.0


# ---------------------------------------------------------------------------
# Daily/weekly integration
# ---------------------------------------------------------------------------

# Cooldown: don't spam fan narratives (days between stories per team)
_NARRATIVE_COOLDOWN_DAYS = 14


def _deliver_narrative(team: Any, game_manager: Any, msg: Any) -> bool:
    """Deliver a fan/board headline to the REAL inbox. Returns delivered.

    Beta-blocker fix: the GUI app passed as ``game_manager`` (main.py's
    ``self``) has no ``.inbox`` -- inboxes live on teams
    (``Team.inbox: EmailInbox``). Reading ``game_manager.inbox`` silently
    dropped every fan/board narrative while the caller still burned its
    cooldown and returned success. Route to the team's own inbox first
    (the club the story is about; chemistry-watch precedent), then the
    app's user team, then a legacy ``game_manager.inbox`` (old mocks).
    Also mirrors the subject onto the news feed when the app offers one.
    Never raises.
    """
    if msg is None:
        return False
    inbox = None
    try:
        inbox = getattr(team, "inbox", None)
        if inbox is None and game_manager is not None:
            inbox = getattr(getattr(game_manager, "user_team", None),
                            "inbox", None)
        if inbox is None and game_manager is not None:
            inbox = getattr(game_manager, "inbox", None)
    except Exception:
        inbox = None
    if inbox is None:
        return False
    try:
        if hasattr(inbox, "add_message"):
            inbox.add_message(msg)
        elif hasattr(inbox, "append"):
            inbox.append(msg)
        else:
            return False
    except Exception:
        return False
    # News feed mirror (league lore), best-effort only.
    try:
        add_news = getattr(game_manager, "add_news", None)
        if callable(add_news):
            add_news(str(getattr(msg, "subject", "") or ""))
    except Exception:
        pass
    return True


def maybe_fire_fan_narrative(team: Any, game_manager: Any = None,
                              current_date: Any = None) -> bool:
    """Check if a fan narrative should fire for this team. Returns True if fired.

    Only fires on tier changes (e.g., content -> angry) or extreme tiers,
    with a cooldown to prevent spam. Never raises.
    """
    try:
        from fan_sentiment import get_fan_sentiment

        sentiment = get_fan_sentiment(team, current_date)
        tier = sentiment_tier(sentiment)

        # Only fire for extreme tiers (furious, ecstatic) or tier changes
        last_tier = getattr(team, "_fan_narrative_last_tier", None)

        should_fire = False
        if tier in (TIER_FURIOUS, TIER_ECSTATIC):
            # Extreme tiers: fire (with cooldown)
            should_fire = True
        elif last_tier and last_tier != tier:
            # Tier changed: fire (e.g., content -> angry is newsworthy)
            # But only if moving to a more extreme tier
            tier_order = [TIER_ECSTATIC, TIER_HAPPY, TIER_CONTENT,
                         TIER_RESTLESS, TIER_ANGRY, TIER_FURIOUS]
            try:
                old_idx = tier_order.index(last_tier)
                new_idx = tier_order.index(tier)
                # Fire if moved 2+ steps, or into angry/furious/ecstatic
                if abs(new_idx - old_idx) >= 2 or tier in (TIER_ANGRY, TIER_FURIOUS, TIER_ECSTATIC):
                    should_fire = True
            except Exception:
                pass

        if not should_fire:
            team._fan_narrative_last_tier = tier
            return False

        # Check cooldown
        try:
            from datetime import date
            last_fired = getattr(team, "_fan_narrative_last_date", None)
            if last_fired and current_date:
                if isinstance(current_date, date) and isinstance(last_fired, date):
                    days = (current_date - last_fired).days
                    if days < _NARRATIVE_COOLDOWN_DAYS:
                        return False
                elif isinstance(current_date, str) and isinstance(last_fired, str):
                    d_now = date.fromisoformat(current_date[:10])
                    d_then = date.fromisoformat(last_fired[:10])
                    if (d_now - d_then).days < _NARRATIVE_COOLDOWN_DAYS:
                        return False
        except Exception:
            pass

        # Generate and deliver the narrative
        narrative = generate_fan_narrative(team, current_date)
        if not narrative:
            team._fan_narrative_last_tier = tier
            return False

        # Deliver via headlines system to the team's real inbox.
        delivered = False
        try:
            from headlines import make_headline
            msg = make_headline(
                "fan_narrative",
                game_date=current_date,
                headline=narrative["headline"],
                body=narrative["body"],
                tier=narrative["tier"],
                team_name=_team_name(team),
            )
            delivered = _deliver_narrative(team, game_manager, msg)
        except Exception:
            delivered = False
        if not delivered:
            # No inbox reached: do NOT burn the cooldown or claim success;
            # next week's check retries instead of losing the story.
            return False

        # Update tracking
        team._fan_narrative_last_tier = tier
        try:
            team._fan_narrative_last_date = current_date
        except Exception:
            pass

        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Boardroom narratives (L4 wire, Muck 2026-10-02)
# ---------------------------------------------------------------------------
# Board pressure isn't just a number in the job-security math -- it's a
# story the world tells: ownership losing patience, the hot seat warming,
# the vote of confidence that means the opposite. These fire on the same
# weekly cadence as fan narratives, with their own cooldown, so the
# pressure the GM feels has a visible reason in the world.

_BOARD_NARRATIVE_COOLDOWN_DAYS = 21


def _gm_name(team: Any) -> str:
    try:
        for _s in (getattr(team, "staff", None) or []):
            try:
                _role = str(getattr(_s, "role", ""))
            except Exception:
                _role = ""
            if "General Manager" in _role and "Assistant" not in _role:
                _fn = str(getattr(_s, "first_name", "") or "")
                _ln = str(getattr(_s, "last_name", "") or "")
                _full = f"{_fn} {_ln}".strip()
                if _full:
                    return _full
    except Exception:
        pass
    return "the GM"


def generate_board_narrative(team: Any,
                             current_date: Any = None) -> Optional[Dict[str, Any]]:
    """Generate a boardroom narrative from current board pressure.

    Returns a narrative dict (or None). Fires when pressure is high
    (ownership losing patience) or when it breaks (relief / vote of
    confidence). Never raises.
    """
    try:
        pressure = board_pressure(team, current_date)
        tname = _team_name(team)
        gm = _gm_name(team)
        was_hot = bool(getattr(team, "_board_narrative_hot", False))

        if pressure >= 0.70 and not was_hot:
            # The seat is warming -- first time crossing the line.
            return {
                "kind": "board_pressure",
                "headline": f"Ownership losing patience in {tname}",
                "body": (f"Whispers out of the {tname} boardroom suggest ownership "
                        f"is losing patience. {gm} is feeling the heat as the "
                        f"fanbase turns -- another bad stretch could make the "
                        f"seat genuinely hot."),
                "weight": 60,
                "audience": "board",
                "hot": True,
            }
        elif pressure >= 0.85 and was_hot:
            # Escalation: it got worse.
            return {
                "kind": "board_pressure",
                "headline": f"Hot seat watch: {gm} under fire in {tname}",
                "body": (f"The {tname} boardroom is no longer whispering. Ownership "
                        f"is openly questioning the direction, and {gm}'s job "
                        f"security is the talk of the league's insider circuit."),
                "weight": 80,
                "audience": "board",
                "hot": True,
            }
        elif pressure < 0.35 and was_hot:
            # Relief: the storm passed.
            return {
                "kind": "board_relief",
                "headline": f"{tname} ownership backs {gm} -- for now",
                "body": (f"After a calming stretch, {tname} ownership has publicly "
                        f"backed {gm}. The dreaded vote of confidence -- which "
                        f"everyone knows means the opposite -- was notably absent."),
                "weight": 40,
                "audience": "board",
                "hot": False,
            }
        return None
    except Exception:
        return None


def maybe_fire_board_narrative(team: Any, game_manager: Any = None,
                               current_date: Any = None) -> bool:
    """Check if a boardroom narrative should fire for this team.

    Fires when board pressure crosses into hot-seat territory, escalates,
    or breaks -- with a cooldown so the boardroom doesn't spam the inbox.
    Never raises.
    """
    try:
        narrative = generate_board_narrative(team, current_date)
        if not narrative:
            return False

        # Cooldown
        try:
            from datetime import date
            last_fired = getattr(team, "_board_narrative_last_date", None)
            if last_fired and current_date:
                if isinstance(current_date, date) and isinstance(last_fired, date):
                    days = (current_date - last_fired).days
                    if days < _BOARD_NARRATIVE_COOLDOWN_DAYS:
                        return False
                elif isinstance(current_date, str) and isinstance(last_fired, str):
                    d_now = date.fromisoformat(current_date[:10])
                    d_then = date.fromisoformat(last_fired[:10])
                    if (d_now - d_then).days < _BOARD_NARRATIVE_COOLDOWN_DAYS:
                        return False
        except Exception:
            pass

        # Deliver via headlines system to the team's real inbox.
        delivered = False
        try:
            from headlines import make_headline
            msg = make_headline(
                "board_narrative",
                game_date=current_date,
                headline=narrative["headline"],
                body=narrative["body"],
                team_name=_team_name(team),
                gm_name=_gm_name(team),
            )
            delivered = _deliver_narrative(team, game_manager, msg)
        except Exception:
            delivered = False
        if not delivered:
            # No inbox reached: don't burn the cooldown / hot-seat state.
            return False

        # Update tracking
        try:
            team._board_narrative_hot = bool(narrative.get("hot", False))
            team._board_narrative_last_date = current_date
        except Exception:
            pass

        return True
    except Exception:
        return False


# --- Native-line hooks preserved in Dec23-24 port (Lane B) ---
def _safe_name(v: Any) -> str:
    """Sanitize a name for use as a .format() substitution value.

    Call-site only: strips "{" / "}" so hostile data can never render as
    leftover template braces in headlines/bodies, and replaces newlines
    with spaces so names can't break single-line output. Never applied
    where names are computed or persisted (news_log etc. keep the
    original values) -- only wrapped around the values at the .format()
    call sites below.
    """
    try:
        _s = str(v)
    except Exception:
        return ""
    return (
        _s.replace("{", "")
        .replace("}", "")
        .replace("\r", " ")
        .replace("\n", " ")
    )
