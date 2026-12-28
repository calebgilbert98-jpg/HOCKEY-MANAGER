# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Explainable Assistant GM: ranked recommendations with plain-language why.

Pure logic module (no tkinter, stdlib only) so it can be unit-tested headless
and reused by any UI. It does NOT invent candidates: callers (trade brain,
waiver wire, line optimizer, free agency) hand in scored inputs and this
module ranks them and explains the ranking in words a GM can argue with.

Inputs per candidate (see ``CandidateInput``):
  * player fit            -- fit_score, 0..100 (role/need/system fit)
  * cap impact            -- cap_delta dollars (+ adds to cap, - sheds),
                             judged against the team's cap_space
  * age curve             -- age (curve derived) and/or age_curve_score 0..100
  * trade-brain ratio     -- value_ratio = value received / value given
                             (1.00 = fair, >1 = you win the value, None = n/a)
  * risk flags            -- tuple of flag strings, e.g. "injury_prone"

Scoring is transparent and published in ``WEIGHTS``: every recommendation
carries a per-component breakdown {raw, normalized 0..100, weight,
contribution} whose contributions sum to the headline score. If a component
is missing (e.g. no value ratio for a line change) its weight is
redistributed proportionally over the rest and the breakdown says so --
nothing is silently scored as zero. A move that does not fit under the cap
is marked infeasible and ranked below every feasible move, however good it
looks, with the shortfall spelled out.

Every recommendation, feasible or not, always has:
  * why_bullets  -- one plain-language bullet per input dimension
  * risk         -- level (low/medium/high) + plain-language summary
  * alternative  -- the best other option (or "do nothing") and when to
                    prefer it
  * verdict      -- one-line call (Do it / Worth it / Only at a discount /
                    Pass / Not legal as-is)

Deterministic: no randomness, no wall clock. Ties break by lower risk
penalty, then candidate_id, so the same inputs always rank the same way.
"""

from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# Published scoring weights (must sum to 1.0). This IS the scoring model;
# there are no hidden terms.
# ---------------------------------------------------------------------------
WEIGHTS = {
    "fit": 0.35,        # does he fill the hole / fit the system?
    "value": 0.25,      # trade-brain value ratio (received / given)
    "cap": 0.15,        # cap efficiency of the move
    "age_curve": 0.15,  # where he sits on the aging curve
    "risk": 0.10,       # inverse of the risk-flag penalty
}

# Risk flag -> (penalty points off the 0..100 risk component, plain text).
# Unknown flags still count (DEFAULT_RISK_PENALTY) and are humanized, so a
# new flag from another system can never be silently ignored.
RISK_FLAGS = {
    "injury_prone": (30, "he has a real injury history, so budget for missed games"),
    "declining": (25, "his game is already sliding year over year"),
    "contract_year_spike": (15, "the big season came in a contract year; expect some give-back"),
    "nmc_blocks_exit": (20, "a no-move clause means you cannot easily get out of this deal"),
    "long_term_big_money": (20, "big money committed for a long time if it goes wrong"),
    "locker_room": (25, "there are locker-room / coachability questions"),
    "small_sample": (15, "the case rests on a small sample of games"),
    "overpay_risk": (15, "the price is at the top of his market range"),
    "waiver_eligible": (10, "he would need waivers to go down, so the roster spot is sticky"),
    "prospect_bust_risk": (20, "prospects this age bust often; the ceiling may never arrive"),
    "cap_crunch_next_year": (15, "this makes next year's cap picture much tighter"),
    "playoff_disappears": (15, "his production has dried up in the playoffs before"),
}
DEFAULT_RISK_PENALTY = 10

CONTENTION_WINDOWS = ("win_now", "balanced", "rebuild")


def _clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, float(x)))


def _money(dollars):
    sign = "-" if dollars < 0 else ""
    return f"{sign}${abs(dollars) / 1_000_000:.2f}M"


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

@dataclass
class TeamContext:
    """The situation recommendations are judged against."""
    team_name: str = "Your team"
    cap_space: float = 0.0            # dollars of room before any move
    contention: str = "balanced"      # win_now | balanced | rebuild
    needs: tuple = ()                 # e.g. ("top-4 RD", "2C")
    peak_age: float = 27.0            # centre of the prime window

    def __post_init__(self):
        if self.contention not in CONTENTION_WINDOWS:
            raise ValueError(f"contention must be one of {CONTENTION_WINDOWS}")
        self.needs = tuple(self.needs)

    def to_dict(self):
        return {"team_name": self.team_name, "cap_space": self.cap_space,
                "contention": self.contention, "needs": list(self.needs),
                "peak_age": self.peak_age}

    @classmethod
    def from_dict(cls, d):
        return cls(team_name=d.get("team_name", "Your team"),
                   cap_space=d.get("cap_space", 0.0),
                   contention=d.get("contention", "balanced"),
                   needs=tuple(d.get("needs", ())),
                   peak_age=d.get("peak_age", 27.0))


@dataclass
class CandidateInput:
    """One possible move, as scored by whichever system proposed it."""
    candidate_id: str
    title: str                        # e.g. "Trade for J. Smith (RD)"
    action: str = "trade"             # trade|sign|waiver|promote|lines|...
    player_name: str = ""
    fit_score: float = 50.0           # 0..100
    fit_note: str = ""                # e.g. "fills the top-4 RD hole"
    cap_delta: float = 0.0            # + adds cap hit, - sheds cap hit
    age: Optional[float] = None
    age_curve_score: Optional[float] = None   # 0..100, overrides derivation
    value_ratio: Optional[float] = None       # received/given, 1.0 = fair
    risk_flags: tuple = ()
    detail: str = ""                  # free-form extra context for the UI

    def __post_init__(self):
        if not self.candidate_id:
            raise ValueError("candidate_id is required")
        if not 0.0 <= self.fit_score <= 100.0:
            raise ValueError("fit_score must be 0..100")
        if self.age_curve_score is not None and not 0.0 <= self.age_curve_score <= 100.0:
            raise ValueError("age_curve_score must be 0..100")
        if self.value_ratio is not None and self.value_ratio < 0:
            raise ValueError("value_ratio cannot be negative")
        self.risk_flags = tuple(self.risk_flags)

    def to_dict(self):
        return {"candidate_id": self.candidate_id, "title": self.title,
                "action": self.action, "player_name": self.player_name,
                "fit_score": self.fit_score, "fit_note": self.fit_note,
                "cap_delta": self.cap_delta, "age": self.age,
                "age_curve_score": self.age_curve_score,
                "value_ratio": self.value_ratio,
                "risk_flags": list(self.risk_flags), "detail": self.detail}

    @classmethod
    def from_dict(cls, d):
        return cls(candidate_id=d["candidate_id"], title=d["title"],
                   action=d.get("action", "trade"),
                   player_name=d.get("player_name", ""),
                   fit_score=d.get("fit_score", 50.0),
                   fit_note=d.get("fit_note", ""),
                   cap_delta=d.get("cap_delta", 0.0), age=d.get("age"),
                   age_curve_score=d.get("age_curve_score"),
                   value_ratio=d.get("value_ratio"),
                   risk_flags=tuple(d.get("risk_flags", ())),
                   detail=d.get("detail", ""))


# ---------------------------------------------------------------------------
# Component scoring (each returns a 0..100 normalized score; formulas are
# deliberately simple enough to explain in one sentence each)
# ---------------------------------------------------------------------------

def age_curve_from_age(age, peak_age=27.0):
    """0..100: 100 in the prime window, sliding either side of it.

    Young players score high-but-not-perfect (still improving, not yet
    proven at peak); past prime the slide steepens, because decline
    accelerates. Rebuilds may pass a younger peak_age to tilt the curve.
    """
    if age is None:
        return None
    if age <= peak_age:
        # 18 -> ~64, rising to 100 at peak: upside, but not there yet.
        return _clamp(100.0 - (peak_age - age) * 4.0)
    return _clamp(100.0 - (age - peak_age) * 9.0)


def cap_efficiency_score(cap_delta, cap_space):
    """0..100. Shedding cap is good; eating most of your room is costly;
    a move that does not fit at all scores 0 (and is flagged infeasible)."""
    if cap_delta <= 0:
        return _clamp(85.0 + min(15.0, -cap_delta / 1_000_000.0 * 3.0))
    if cap_delta > cap_space:
        return 0.0
    if cap_space <= 0:
        return 0.0
    # Uses 0% of room -> 75, uses 100% of room -> 35.
    return _clamp(75.0 - 40.0 * (cap_delta / cap_space))


def value_ratio_score(value_ratio):
    """0..100. Ratio 0.60 -> 0, fair 1.00 -> 50, 1.40+ -> 100."""
    if value_ratio is None:
        return None
    return _clamp((value_ratio - 0.60) / 0.80 * 100.0)


def risk_penalty(risk_flags):
    return sum(RISK_FLAGS.get(f, (DEFAULT_RISK_PENALTY, ""))[0]
               for f in risk_flags)


def risk_level(risk_flags):
    p = risk_penalty(risk_flags)
    if p >= 40:
        return "high"
    if p >= 15:
        return "medium"
    return "low"


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

@dataclass
class ExplainedRecommendation:
    candidate_id: str
    title: str
    action: str
    rank: int
    score: float                      # 0..100, = sum of contributions
    feasible: bool
    verdict: str
    confidence: str                   # high|medium|low (data completeness)
    why_bullets: list = field(default_factory=list)
    risk_level: str = "low"
    risk_summary: str = ""
    alternative: str = ""
    breakdown: dict = field(default_factory=dict)  # component -> {...}
    candidate: dict = field(default_factory=dict)  # CandidateInput.to_dict()

    def to_dict(self):
        return {"candidate_id": self.candidate_id, "title": self.title,
                "action": self.action, "rank": self.rank, "score": self.score,
                "feasible": self.feasible, "verdict": self.verdict,
                "confidence": self.confidence,
                "why_bullets": list(self.why_bullets),
                "risk_level": self.risk_level,
                "risk_summary": self.risk_summary,
                "alternative": self.alternative,
                "breakdown": {k: dict(v) for k, v in self.breakdown.items()},
                "candidate": dict(self.candidate)}

    @classmethod
    def from_dict(cls, d):
        return cls(candidate_id=d["candidate_id"], title=d["title"],
                   action=d.get("action", "trade"), rank=d["rank"],
                   score=d["score"], feasible=d["feasible"],
                   verdict=d["verdict"], confidence=d["confidence"],
                   why_bullets=list(d.get("why_bullets", [])),
                   risk_level=d.get("risk_level", "low"),
                   risk_summary=d.get("risk_summary", ""),
                   alternative=d.get("alternative", ""),
                   breakdown={k: dict(v) for k, v in d.get("breakdown", {}).items()},
                   candidate=dict(d.get("candidate", {})))


def _verdict(score, feasible):
    if not feasible:
        return "Not legal as-is"
    if score >= 72:
        return "Do it"
    if score >= 58:
        return "Worth it"
    if score >= 45:
        return "Only at a discount"
    return "Pass"


def _score_candidate(cand, ctx):
    """Return (score, feasible, breakdown, component_scores)."""
    age_score = cand.age_curve_score
    if age_score is None:
        age_score = age_curve_from_age(cand.age, ctx.peak_age)
    components = {
        "fit": float(cand.fit_score),
        "value": value_ratio_score(cand.value_ratio),
        "cap": cap_efficiency_score(cand.cap_delta, ctx.cap_space),
        "age_curve": age_score,
        "risk": _clamp(100.0 - risk_penalty(cand.risk_flags)),
    }
    raws = {
        "fit": cand.fit_score,
        "value": cand.value_ratio,
        "cap": cand.cap_delta,
        "age_curve": cand.age if cand.age_curve_score is None else cand.age_curve_score,
        "risk": list(cand.risk_flags),
    }
    present = {k: v for k, v in components.items() if v is not None}
    total_weight = sum(WEIGHTS[k] for k in present)
    breakdown = {}
    score = 0.0
    for name in WEIGHTS:  # stable, published order
        if name not in present:
            breakdown[name] = {"raw": raws[name], "normalized": None,
                               "weight": 0.0, "contribution": 0.0,
                               "note": "no input supplied; weight redistributed"}
            continue
        weight = WEIGHTS[name] / total_weight
        contribution = present[name] * weight
        score += contribution
        breakdown[name] = {"raw": raws[name],
                           "normalized": round(present[name], 2),
                           "weight": round(weight, 4),
                           "contribution": round(contribution, 2)}
    # Headline score is defined as the sum of the shown contributions, so
    # the arithmetic a user checks on screen always adds up.
    score = round(sum(b["contribution"] for b in breakdown.values()), 2)
    feasible = cand.cap_delta <= ctx.cap_space
    return score, feasible, breakdown, components


def _why_bullets(cand, ctx, components, feasible):
    who = cand.player_name or "He"
    bullets = []

    # Fit
    fit_word = ("an excellent fit" if cand.fit_score >= 80 else
                "a good fit" if cand.fit_score >= 65 else
                "an okay fit" if cand.fit_score >= 50 else
                "a poor fit")
    note = f" -- {cand.fit_note}" if cand.fit_note else ""
    needs = f" Your stated needs: {', '.join(ctx.needs)}." if ctx.needs else ""
    bullets.append(f"Fit {cand.fit_score:.0f}/100: {fit_word} for {ctx.team_name}{note}.{needs}")

    # Value ratio
    if cand.value_ratio is None:
        bullets.append("Value: no trade-brain value estimate for this move, "
                       "so it is judged on fit, cap, age and risk alone.")
    elif cand.value_ratio >= 1.10:
        bullets.append(f"Value: you get about ${cand.value_ratio:.2f} of value for every "
                       f"$1.00 you give up -- a clear win on price.")
    elif cand.value_ratio >= 0.95:
        bullets.append(f"Value: roughly fair ({cand.value_ratio:.2f} back per $1.00 given up); "
                       "the case has to come from fit, not a bargain.")
    else:
        bullets.append(f"Value: you only get about ${cand.value_ratio:.2f} back per $1.00 "
                       "given up -- you are paying a premium, so fit had better be perfect.")

    # Cap
    room_after = ctx.cap_space - cand.cap_delta
    if not feasible:
        bullets.append(f"Cap: this adds {_money(cand.cap_delta)} but you only have "
                       f"{_money(ctx.cap_space)} of room -- it does not fit without "
                       f"moving out at least {_money(-room_after)} first.")
    elif cand.cap_delta < 0:
        bullets.append(f"Cap: it actually frees {_money(-cand.cap_delta)}, leaving "
                       f"{_money(room_after)} of room for the next move.")
    elif cand.cap_delta == 0:
        bullets.append(f"Cap: cap-neutral; your {_money(ctx.cap_space)} of room is untouched.")
    else:
        bullets.append(f"Cap: it uses {_money(cand.cap_delta)} of your "
                       f"{_money(ctx.cap_space)} of room, leaving {_money(room_after)}.")

    # Age curve
    if components["age_curve"] is None:
        bullets.append("Age curve: no age supplied, so no aging judgement is baked in.")
    elif cand.age is not None:
        if cand.age < ctx.peak_age - 3:
            bullets.append(f"Age curve: at {cand.age:.0f} {who.lower() if who != 'He' else 'he'} is "
                           "still climbing toward his prime -- you are buying future years too.")
        elif cand.age <= ctx.peak_age + 2:
            bullets.append(f"Age curve: at {cand.age:.0f} he is in his prime window; "
                           "expect peak performance now, not later.")
        else:
            bullets.append(f"Age curve: at {cand.age:.0f} he is past prime and sliding; "
                           "price him for what he will be, not what he was.")
    else:
        bullets.append(f"Age curve: scored {components['age_curve']:.0f}/100 by the "
                       "development model (higher = more prime years ahead).")

    # Contention fit
    if ctx.contention == "win_now" and cand.age is not None and cand.age >= ctx.peak_age + 3:
        bullets.append("Window: you are in win-now mode, so a veteran's short runway "
                       "hurts less here than it would a rebuilding team.")
    elif ctx.contention == "rebuild" and cand.age is not None and cand.age >= ctx.peak_age + 3:
        bullets.append("Window: you are rebuilding -- a past-prime player spends his "
                       "best remaining years before your window opens.")

    # Risk flags, in plain language
    if cand.risk_flags:
        for flag in cand.risk_flags:
            text = RISK_FLAGS.get(flag, (None, None))[1]
            bullets.append(f"Risk flag: {text}." if text else
                           f"Risk flag: {flag.replace('_', ' ')}.")
    else:
        bullets.append("Risk: no red flags attached to this move.")
    return bullets


def _risk_summary(cand):
    level = risk_level(cand.risk_flags)
    if not cand.risk_flags:
        return level, "Low risk: nothing flagged. The main downside is simply that it may not work."
    texts = [RISK_FLAGS.get(f, (None, f.replace("_", " ")))[1] for f in cand.risk_flags]
    return level, f"{level.capitalize()} risk: " + "; ".join(texts) + "."


def _alternative_text(rec_cand, rec_score, ranked):
    """Best *other* feasible option, or do-nothing. `ranked` is the full
    sorted list of (cand, score, feasible)."""
    for cand, score, feasible in ranked:
        if cand.candidate_id == rec_cand.candidate_id or not feasible:
            continue
        gap = round(rec_score - score, 1)
        reasons = []
        if cand.cap_delta < rec_cand.cap_delta:
            reasons.append(f"it is {_money(rec_cand.cap_delta - cand.cap_delta)} cheaper on the cap")
        if (cand.age is not None and rec_cand.age is not None
                and cand.age < rec_cand.age):
            reasons.append(f"he is younger ({cand.age:.0f} vs {rec_cand.age:.0f})")
        if risk_penalty(cand.risk_flags) < risk_penalty(rec_cand.risk_flags):
            reasons.append("it carries less risk")
        when = (" Prefer it if " + " and ".join(reasons) + " matters more than the score gap."
                if reasons else " Prefer it only if you disagree with the fit/value inputs above.")
        gap_text = (f"{abs(gap):.1f} points behind this option" if gap >= 0
                    else f"{abs(gap):.1f} points ahead of this option")
        return f"Alternative: {cand.title} (score {score:.1f}, {gap_text}).{when}"
    return ("Alternative: do nothing and keep the current roster and cap room. "
            "Prefer it if you think the fit or value inputs above are too generous.")


def explain_recommendations(candidates, context=None):
    """Rank `candidates` (CandidateInput or dict) for `context`
    (TeamContext or dict) and explain every one. Returns a list of
    ExplainedRecommendation, best first; infeasible moves rank last."""
    ctx = context if isinstance(context, TeamContext) else TeamContext.from_dict(context or {})
    cands = [c if isinstance(c, CandidateInput) else CandidateInput.from_dict(c)
             for c in candidates]
    ids = [c.candidate_id for c in cands]
    if len(set(ids)) != len(ids):
        raise ValueError("candidate_id values must be unique")

    scored = []
    for cand in cands:
        score, feasible, breakdown, components = _score_candidate(cand, ctx)
        scored.append((cand, score, feasible, breakdown, components))
    # Feasible first, then score, then lower risk, then id (deterministic).
    scored.sort(key=lambda s: (not s[2], -s[1], risk_penalty(s[0].risk_flags),
                               s[0].candidate_id))
    ranked = [(c, s, f) for c, s, f, _, _ in scored]

    out = []
    for i, (cand, score, feasible, breakdown, components) in enumerate(scored, 1):
        missing = sum(1 for v in components.values() if v is None)
        confidence = "high" if missing == 0 else "medium" if missing == 1 else "low"
        level, summary = _risk_summary(cand)
        out.append(ExplainedRecommendation(
            candidate_id=cand.candidate_id, title=cand.title,
            action=cand.action, rank=i, score=score, feasible=feasible,
            verdict=_verdict(score, feasible), confidence=confidence,
            why_bullets=_why_bullets(cand, ctx, components, feasible),
            risk_level=level, risk_summary=summary,
            alternative=_alternative_text(cand, score, ranked),
            breakdown=breakdown, candidate=cand.to_dict()))
    return out


def render_text(recommendations, context=None):
    """Plain-text report a UI / inbox / digest can drop in verbatim."""
    lines = []
    if context is not None:
        ctx = context if isinstance(context, TeamContext) else TeamContext.from_dict(context)
        lines.append(f"Assistant GM -- {ctx.team_name} "
                     f"({ctx.contention.replace('_', ' ')}, {_money(ctx.cap_space)} cap room)")
        lines.append("Scoring: " + ", ".join(
            f"{k} {int(v * 100)}%" for k, v in WEIGHTS.items()))
        lines.append("")
    if not recommendations:
        lines.append("No recommendations: no candidates were supplied.")
        return "\n".join(lines)
    for rec in recommendations:
        flag = "" if rec.feasible else "  [DOES NOT FIT UNDER CAP]"
        lines.append(f"{rec.rank}. {rec.title} -- {rec.score:.1f}/100, {rec.verdict}{flag}")
        for bullet in rec.why_bullets:
            lines.append(f"   - {bullet}")
        lines.append(f"   Risk: {rec.risk_summary}")
        lines.append(f"   {rec.alternative}")
        parts = ", ".join(
            f"{k} {v['contribution']:.1f}" for k, v in rec.breakdown.items()
            if v["normalized"] is not None)
        lines.append(f"   Score breakdown (points): {parts} = {rec.score:.1f}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
