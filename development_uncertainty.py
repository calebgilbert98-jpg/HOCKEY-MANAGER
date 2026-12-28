# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Development uncertainty: scout belief vs hidden truth, archetypes, rushing.
STATUS (2026-12-24): SUPERSEDED as a live system -- potential_bands +
prospect_development own development truth/belief in production.
This module is the Monte Carlo QA/reference model; do not wire it
live (double-rolled busts; belief reads the sealed true ceiling).

A self-contained, duck-typed model of *how unsure everyone is* about a
prospect, and of the ways his career can surprise that belief:

- Scout belief vs true potential.  Belief = truth + error, where the error
  sigma is scaled by scout skill, shrinks with viewings (roughly
  1/sqrt(viewings), the usual averaging law), is wider for teenagers and
  wider still for goalies.  Refining a belief with more viewings keeps the
  old error partially correlated -- scouts anchor -- while still narrowing
  the distribution to the new sigma.
- Growth-curve accuracy by age.  A logistic maturity curve (fraction of
  the gap to the ceiling typically closed by each age) plus the sigma of
  individual deviation around it: wide at 17-18, narrow near the peak.
- Bust / late-bloomer / early-peak / standard archetype rolls, with
  explicit probabilities (goalies bust and bloom late more often).
  The archetype moves the *realised* ceiling, the peak age, the curve
  centre and how much the organisation's quality can unlock or bury him.
  It composes with the existing development_arc (70/15/15 in
  game_classes): late_bloomer/early_peak map straight across, bust and
  standard both ride the "standard" arc -- bust is an outcome axis, not
  a curve shape.  See ``DevelopmentProfile.development_arc``.
- Goalie curve: peak ~2.8 years later than skaters, outcome variance
  ~1.45x, belief sigma ~1.27x.  Goalies are voodoo; price it in.
- Rushing harm: real NHL minutes before a prospect is ready (by age and
  by overall vs the NHL-ready bar) permanently shave his ceiling and
  delay his curve.  Minutes for a ready player cost nothing.
- Organisation development quality: shifts the realised ceiling
  (+/- ~2.2 overall from worst to best), slides the curve centre, and --
  when known at roll time -- moves the bust probability.  Late bloomers
  are the most org-sensitive, early peaks the least (mirrors
  ARC_ENV_SENSITIVITY in game_classes).

Scales mirror the live game so this drops in without translation:
overall ~62-90, potential grades F..A+ with ceilings F=62, D=69, C=76,
B=82, A=87 (+/-3 for +/- grades, so A+=90), skater peak in the late 20s,
goalies shifted later.

Duck-typing: every entry point accepts plain numbers, dicts, or objects
with the usual attribute names (age, overall_rating()/overall,
primary_position/position, true_potential_grade/potential_grade,
judging_potential/scouting skill fields, development_quality/...).
Nothing here imports the rest of the game, and nothing mutates a player
unless ``apply_to_player`` is called explicitly.

Determinism: pass an int seed or a ``random.Random`` anywhere an ``rng``
is accepted; the same seed always reproduces the same profile, belief and
career trajectory.  All state objects round-trip through
``to_dict``/``from_dict`` with JSON-safe values.
"""

import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "POTENTIAL_LADDER", "GRADE_CEILING", "ARCHETYPES",
    "ARCHETYPE_PROBABILITIES", "ARCHETYPE_MODIFIERS",
    "grade_ceiling", "ceiling_to_grade", "is_goalie",
    "belief_sigma", "scout_belief", "refine_belief", "belief_for_player",
    "ScoutBelief",
    "peak_age_mean", "roll_peak_age", "growth_fraction",
    "curve_sigma", "curve_accuracy", "expected_overall_at_age",
    "archetype_probabilities", "roll_archetype",
    "readiness", "rushing_harm", "RushingAssessment",
    "org_quality_score", "org_effect", "OrgEffect",
    "DevelopmentProfile", "create_profile",
    "CareerSimulation", "simulate_career", "simulate_prospect",
]

# ---------------------------------------------------------------------------
# Scales (mirror game_classes.Player._potential_cap / POTENTIAL_LADDER)
# ---------------------------------------------------------------------------
POTENTIAL_LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
                    "A-", "A", "A+"]
_GRADE_BASE = {"A": 87.0, "B": 82.0, "C": 76.0, "D": 69.0, "F": 62.0}
GRADE_CEILING: Dict[str, float] = {}
for _g in POTENTIAL_LADDER:
    _cap = _GRADE_BASE[_g[0]]
    if len(_g) > 1:
        _cap += 3.0 if _g[1] == "+" else -3.0
    GRADE_CEILING[_g] = _cap

OVERALL_FLOOR = 40.0
OVERALL_CEILING = 99.0

# ---------------------------------------------------------------------------
# Archetypes.  Probabilities are the neutral-pedigree, neutral-org,
# neutral-work-ethic base rates; roll_archetype adjusts them in bounded
# ways.  Goalies: more busts, more late bloomers, fewer early peaks --
# their curve is later and noisier, so both tails fatten.
# ---------------------------------------------------------------------------
ARCHETYPES = ("bust", "standard", "late_bloomer", "early_peak")
ARCHETYPE_PROBABILITIES: Dict[str, Dict[str, float]] = {
    "skater": {"bust": 0.18, "standard": 0.52,
               "late_bloomer": 0.15, "early_peak": 0.15},
    "goalie": {"bust": 0.24, "standard": 0.48,
               "late_bloomer": 0.20, "early_peak": 0.08},
}
# ceiling_delta: realised ceiling = true ceiling + N(mean, sd) [goalie sd
# is further scaled by GOALIE_VARIANCE_MULT].  peak_shift / curve_shift:
# years added to peak age / maturity-curve centre.  org_sensitivity:
# how much org quality moves this archetype (cf. ARC_ENV_SENSITIVITY).
ARCHETYPE_MODIFIERS: Dict[str, Dict[str, float]] = {
    "bust":         {"ceiling_delta_mean": -9.0, "ceiling_delta_sd": 3.0,
                     "peak_shift": -1.0, "curve_shift": 0.8,
                     "org_sensitivity": 1.1},
    "standard":     {"ceiling_delta_mean": 0.0, "ceiling_delta_sd": 2.2,
                     "peak_shift": 0.0, "curve_shift": 0.0,
                     "org_sensitivity": 1.0},
    "late_bloomer": {"ceiling_delta_mean": 1.5, "ceiling_delta_sd": 2.5,
                     "peak_shift": 3.0, "curve_shift": 2.6,
                     "org_sensitivity": 1.3},
    "early_peak":   {"ceiling_delta_mean": 0.5, "ceiling_delta_sd": 2.0,
                     "peak_shift": -2.5, "curve_shift": -2.2,
                     "org_sensitivity": 0.7},
}
# A realised peak at least this far below the true ceiling counts as a
# bust outcome (whatever archetype was rolled).
BUST_SHORTFALL = 6.0

SKATER_PEAK_MEAN = 26.8
GOALIE_PEAK_MEAN = 29.6          # +2.8y: later peak (game uses +2 shift;
                                 # the extra is the fatter late tail)
SKATER_PEAK_SD = 1.6
GOALIE_PEAK_SD = 2.3             # wider spread of peak ages, too
GOALIE_VARIANCE_MULT = 1.45      # sd multiplier on ceiling outcomes
GOALIE_BELIEF_MULT = 1.27        # sd multiplier on scout error

# NHL-ready bars for the rushing model.
READY_OVERALL = {"skater": 72.0, "goalie": 74.0}
READY_AGE = {"skater": 20.0, "goalie": 22.0}
MAX_RUSHING_HARM = 7.0           # ceiling points, career-cumulative cap


# ---------------------------------------------------------------------------
# Small helpers: clamping, RNG coercion, duck-typed field access
# ---------------------------------------------------------------------------
def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def _coerce_rng(rng: Any = None) -> random.Random:
    """Accept None (global career stream), an int/str seed, or a Random."""
    if isinstance(rng, random.Random):
        return rng
    if rng is None:
        return random  # career stream (rng_state.py)
    return random.Random(rng)


def _get(obj: Any, names: Sequence[str], default: Any = None) -> Any:
    """First present field among `names`, from a dict or an object.

    Callable values (e.g. Player.overall_rating) are called with no args.
    """
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict):
            if name in obj and obj[name] is not None:
                val = obj[name]
            else:
                continue
        else:
            val = getattr(obj, name, None)
            if val is None:
                continue
        if callable(val):
            try:
                val = val()
            except TypeError:
                continue
        if val is not None:
            return val
    return default


def _as_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if val is None or isinstance(val, bool):
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _score_0_100(val: Any, default: float = 50.0) -> float:
    """Normalise a skill/quality score to 0-100.

    Accepts 0-100 directly, a 0-1 fraction (<=1.0), or a label
    (poor/weak/below_average/average/good/elite...).  Duck-typed objects
    are handled by the callers extracting a field first.
    """
    if isinstance(val, str):
        labels = {"terrible": 10.0, "poor": 20.0, "weak": 30.0,
                  "below_average": 35.0, "average": 50.0, "good": 70.0,
                  "strong": 75.0, "elite": 90.0, "world_class": 95.0}
        key = val.strip().lower().replace(" ", "_").replace("-", "_")
        if key in labels:
            return labels[key]
        val = _as_float(val, None)
        if val is None:
            return default
    num = _as_float(val, None)
    if num is None:
        return default
    if num <= 1.0:               # fraction form
        num *= 100.0
    return _clamp(num, 0.0, 100.0)


def grade_ceiling(grade: Any) -> Optional[float]:
    """Overall ceiling implied by a potential grade ('B+' -> 85)."""
    if grade is None:
        return None
    if isinstance(grade, (int, float)) and not isinstance(grade, bool):
        return _clamp(float(grade), OVERALL_FLOOR, OVERALL_CEILING)
    g = str(grade).strip().upper()
    return GRADE_CEILING.get(g)


def ceiling_to_grade(ceiling: float) -> str:
    """Nearest potential grade for a numeric ceiling (85 -> 'B+')."""
    return min(POTENTIAL_LADDER,
               key=lambda g: (abs(GRADE_CEILING[g] - ceiling), g))


def is_goalie(player: Any = None, position: Any = None) -> bool:
    """Duck-typed goalie check: bool flag, position enum/str, or dict."""
    if isinstance(player, bool):
        return player
    flag = _get(player, ("is_goalie", "goalie"))
    if isinstance(flag, bool):
        return flag
    pos = position if position is not None else _get(
        player, ("primary_position", "position", "pos"))
    if pos is None:
        return False
    text = str(getattr(pos, "value", pos)).strip().upper()
    return text in ("G", "GOALIE", "GOALTENDER") or "GOALIE" in text


def _player_age(player: Any, default: float = 18.0) -> float:
    return _as_float(_get(player, ("age",)), default) or default


def _player_overall(player: Any, default: Optional[float] = None
                    ) -> Optional[float]:
    return _as_float(_get(player, ("overall_rating", "overall", "ovr",
                                   "current_overall")), default)


def _player_true_ceiling(player: Any) -> Optional[float]:
    """Hidden-truth ceiling from numeric fields or the true grade."""
    num = _as_float(_get(player, ("true_potential", "true_ceiling",
                                  "potential_overall", "ceiling")))
    if num is not None:
        return _clamp(num, OVERALL_FLOOR, OVERALL_CEILING)
    return grade_ceiling(_get(player, ("true_potential_grade",)))


def _player_believed_ceiling(player: Any) -> Optional[float]:
    num = _as_float(_get(player, ("believed_potential", "scouted_potential",
                                  "displayed_potential")))
    if num is not None:
        return _clamp(num, OVERALL_FLOOR, OVERALL_CEILING)
    return grade_ceiling(_get(player, ("potential_grade",
                                       "displayed_potential_grade")))


def _scout_skill(scout: Any, default: float = 50.0) -> float:
    if scout is None or isinstance(scout, (int, float, str)):
        return _score_0_100(scout, default)
    val = _get(scout, ("judging_potential", "judge_potential",
                       "scouting_skill", "scout_skill", "skill",
                       "potential_judging", "rating", "overall"))
    return _score_0_100(val, default)


# ---------------------------------------------------------------------------
# Scout belief vs true potential
# ---------------------------------------------------------------------------
def belief_sigma(scout_skill: Any = 50.0, viewings: float = 1.0,
                 age: float = 18.0, goalie: bool = False) -> float:
    """Std-dev (overall points) of scout error about the true ceiling.

    belief = truth + N(0, sigma).  Sigma falls with scout skill
    (0 -> 1.45x, 50 -> 1.0x, 100 -> 0.55x), falls with viewings as
    1/sqrt(1 + 0.6*viewings) (0 viewings = prior-only gossip), is wider
    for teenagers and narrower for 23+ players whose games are mostly
    known, and is wider for goalies at every setting.
    """
    skill = _scout_skill(scout_skill)
    base = 6.0 * (GOALIE_BELIEF_MULT if goalie else 1.0)
    skill_mult = 1.45 - 0.009 * skill
    viewing_mult = 1.0 / math.sqrt(1.0 + 0.6 * max(0.0, float(viewings)))
    age_mult = _clamp(1.0 + max(0.0, 20.0 - age) * 0.06
                      - max(0.0, age - 21.0) * 0.05, 0.70, 1.25)
    return _clamp(base * skill_mult * viewing_mult * age_mult, 0.75, 12.0)


@dataclass
class ScoutBelief:
    """What the scouts think the ceiling is, and how sure they are."""
    belief: float                # believed ceiling (overall points)
    sigma: float                 # error std-dev around the truth
    scout_skill: float = 50.0
    viewings: float = 1.0
    age: float = 18.0
    goalie: bool = False

    @property
    def belief_grade(self) -> str:
        return ceiling_to_grade(self.belief)

    @property
    def confidence(self) -> float:
        """0-1 shorthand: 1 at sigma 0, 0 at sigma >= 12."""
        return _clamp(1.0 - self.sigma / 12.0, 0.0, 1.0)

    def interval(self, z: float = 1.28) -> Tuple[float, float]:
        """Central interval for the truth (default ~80%, z=1.28)."""
        return (self.belief - z * self.sigma,
                self.belief + z * self.sigma)

    def error_vs(self, true_ceiling: float) -> float:
        return self.belief - true_ceiling

    def to_dict(self) -> Dict[str, Any]:
        return {"belief": self.belief, "sigma": self.sigma,
                "scout_skill": self.scout_skill, "viewings": self.viewings,
                "age": self.age, "goalie": self.goalie}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScoutBelief":
        return cls(belief=float(data["belief"]), sigma=float(data["sigma"]),
                   scout_skill=float(data.get("scout_skill", 50.0)),
                   viewings=float(data.get("viewings", 1.0)),
                   age=float(data.get("age", 18.0)),
                   goalie=bool(data.get("goalie", False)))


def scout_belief(true_ceiling: float, scout_skill: Any = 50.0,
                 viewings: float = 1.0, age: float = 18.0,
                 goalie: bool = False, rng: Any = None) -> ScoutBelief:
    """Draw a scout belief: truth + skill/viewing-scaled error."""
    r = _coerce_rng(rng)
    skill = _scout_skill(scout_skill)
    sigma = belief_sigma(skill, viewings, age, goalie)
    belief = _clamp(true_ceiling + r.gauss(0.0, sigma),
                    OVERALL_FLOOR, OVERALL_CEILING)
    return ScoutBelief(belief=belief, sigma=sigma, scout_skill=skill,
                       viewings=float(viewings), age=float(age),
                       goalie=bool(goalie))


def refine_belief(prior: ScoutBelief, true_ceiling: float,
                  additional_viewings: float = 1.0,
                  scout_skill: Any = None, age: Optional[float] = None,
                  rng: Any = None) -> ScoutBelief:
    """Add viewings to an existing belief; error narrows, with anchoring.

    The new error keeps correlation rho=0.6 with the old error (scouts
    anchor on their first impression) and is rescaled so its marginal
    distribution is exactly N(0, new_sigma): repeated refinement really
    does converge on the truth, just not in one jump.
    """
    r = _coerce_rng(rng)
    skill = prior.scout_skill if scout_skill is None \
        else _scout_skill(scout_skill)
    new_age = prior.age if age is None else float(age)
    new_viewings = prior.viewings + max(0.0, float(additional_viewings))
    new_sigma = belief_sigma(skill, new_viewings, new_age, prior.goalie)
    rho = 0.6
    old_error = prior.belief - true_ceiling
    # Standardise the old error, blend with fresh noise, rescale.
    z_old = old_error / prior.sigma if prior.sigma > 0 else 0.0
    z_new = rho * z_old + math.sqrt(1.0 - rho * rho) * r.gauss(0.0, 1.0)
    belief = _clamp(true_ceiling + z_new * new_sigma,
                    OVERALL_FLOOR, OVERALL_CEILING)
    return ScoutBelief(belief=belief, sigma=new_sigma, scout_skill=skill,
                       viewings=new_viewings, age=new_age,
                       goalie=prior.goalie)


def belief_for_player(player: Any, scout: Any = None,
                      viewings: Optional[float] = None,
                      rng: Any = None) -> ScoutBelief:
    """Scout belief about a duck-typed player (truth read, never written)."""
    goalie = is_goalie(player)
    age = _player_age(player)
    truth = _player_true_ceiling(player)
    if truth is None:
        # No hidden truth on the object: centre on the displayed grade
        # (or current overall + a typical remaining gap) -- belief about
        # an unknown truth is still well-defined as a distribution.
        truth = _player_believed_ceiling(player)
    if truth is None:
        current = _player_overall(player, 62.0) or 62.0
        truth = current + (26.0 if goalie else 20.0)
    if viewings is None:
        viewings = _as_float(_get(player, ("scouting_viewings", "viewings")),
                             1.0) or 1.0
    return scout_belief(truth, _scout_skill(scout), viewings, age, goalie,
                        rng=rng)


# ---------------------------------------------------------------------------
# Growth curve: maturity by age, and accuracy of that curve by age
# ---------------------------------------------------------------------------
def _curve_params(goalie: bool, archetype: str = "standard"
                  ) -> Tuple[float, float]:
    """(centre age, steepness) of the logistic maturity curve."""
    centre = 23.2 if goalie else 20.8
    steep = 0.50 if goalie else 0.62
    centre += ARCHETYPE_MODIFIERS.get(archetype, {}).get("curve_shift", 0.0)
    return centre, steep


def growth_fraction(age: float, goalie: bool = False,
                    archetype: str = "standard") -> float:
    """Fraction of the age-17-to-ceiling gap typically closed by `age`.

    Logistic maturity, renormalised so fraction(17)=0 and the curve
    asymptotes to 1.  Late bloomers sit well below standard at 20 and
    catch up by ~29; goalies lag skaters by ~2.4 years at every age.
    """
    centre, steep = _curve_params(goalie, archetype)

    def raw(a: float) -> float:
        return 1.0 / (1.0 + math.exp(-steep * (a - centre)))

    lo = raw(17.0)
    return _clamp((raw(float(age)) - lo) / (1.0 - lo), 0.0, 1.0)


def curve_sigma(age: float, goalie: bool = False,
                archetype: str = "standard") -> float:
    """Std-dev (overall points) of individual deviation from the curve.

    The curve is a population average; at 17-18 individuals scatter
    +/-5-6 points around it, by the mid-20s +/-2, near the peak ~1.5.
    Goalies scatter 1.35x wider at every age; late bloomers scatter
    wider while young (nobody knows if the bloom is coming).
    """
    sigma = 1.5 + 4.5 * math.exp(-max(0.0, age - 17.0) / 4.5)
    if goalie:
        sigma *= 1.35
    if archetype == "late_bloomer" and age < 24:
        sigma *= 1.2
    elif archetype == "early_peak":
        sigma *= 0.9
    return sigma


def curve_accuracy(age: float, goalie: bool = False,
                   archetype: str = "standard") -> float:
    """0-1 shorthand for how much to trust the curve at this age."""
    return 1.0 / (1.0 + curve_sigma(age, goalie, archetype) / 3.0)


def peak_age_mean(goalie: bool = False, archetype: str = "standard"
                  ) -> float:
    base = GOALIE_PEAK_MEAN if goalie else SKATER_PEAK_MEAN
    return base + ARCHETYPE_MODIFIERS.get(archetype, {}).get("peak_shift", 0.0)


def roll_peak_age(rng: Any = None, goalie: bool = False,
                  archetype: str = "standard") -> float:
    """Individual peak age: goalies later *and* more spread out."""
    r = _coerce_rng(rng)
    sd = GOALIE_PEAK_SD if goalie else SKATER_PEAK_SD
    return _clamp(r.gauss(peak_age_mean(goalie, archetype), sd), 21.0, 36.0)


def expected_overall_at_age(ceiling: float, age: float,
                            start_overall: Optional[float] = None,
                            start_age: float = 17.0, goalie: bool = False,
                            archetype: str = "standard") -> float:
    """Curve-expected overall at `age` on the way to `ceiling`.

    Anchored at (start_age, start_overall); defaults assume a typical
    draft-age gap (ceiling-20 skater, ceiling-26 goalie at 17).
    """
    if start_overall is None:
        start_overall = ceiling - (26.0 if goalie else 20.0)
    f_start = growth_fraction(start_age, goalie, archetype)
    f_age = growth_fraction(age, goalie, archetype)
    if f_start >= 0.999:
        return ceiling
    frac = _clamp((f_age - f_start) / (1.0 - f_start), 0.0, 1.0)
    return start_overall + (ceiling - start_overall) * frac


# ---------------------------------------------------------------------------
# Archetype rolls
# ---------------------------------------------------------------------------
def archetype_probabilities(goalie: bool = False,
                            draft_round: Optional[float] = None,
                            work_ethic: Any = None,
                            org_quality: Any = None) -> Dict[str, float]:
    """Archetype probabilities after bounded pedigree/effort/org tweaks.

    Neutral inputs return ARCHETYPE_PROBABILITIES exactly.  A 1st-rounder
    busts less than a 7th-rounder (pedigree is information, not destiny:
    the swing is capped), work ethic trades bust for late-bloomer, and a
    strong organisation rescues some would-be busts.  Always renormalised
    and floored so no archetype ever becomes impossible.
    """
    probs = dict(ARCHETYPE_PROBABILITIES["goalie" if goalie else "skater"])
    if draft_round is not None:
        # round 1: bust x0.70, round 4: x1.0, round 7: x1.30
        factor = _clamp(1.0 + (float(draft_round) - 4.0) * 0.10, 0.70, 1.30)
        probs["bust"] *= factor
        probs["standard"] *= 2.0 - factor if factor < 1.0 else 1.0
    if work_ethic is not None:
        ethic = (_score_0_100(work_ethic) - 50.0) / 50.0   # -1..1
        probs["bust"] *= 1.0 - 0.25 * ethic
        probs["late_bloomer"] *= 1.0 + 0.20 * ethic
    if org_quality is not None:
        org = (org_quality_score(org_quality) - 50.0) / 50.0
        probs["bust"] *= 1.0 - 0.20 * org
        probs["late_bloomer"] *= 1.0 + 0.10 * org
    probs = {k: max(0.01, v) for k, v in probs.items()}
    total = sum(probs.values())
    return {k: v / total for k, v in probs.items()}


def roll_archetype(rng: Any = None, goalie: bool = False,
                   draft_round: Optional[float] = None,
                   work_ethic: Any = None,
                   org_quality: Any = None) -> str:
    r = _coerce_rng(rng)
    probs = archetype_probabilities(goalie, draft_round, work_ethic,
                                    org_quality)
    roll = r.random()
    cumulative = 0.0
    for name in ARCHETYPES:
        cumulative += probs[name]
        if roll < cumulative:
            return name
    return "standard"


# ---------------------------------------------------------------------------
# Organisation development quality
# ---------------------------------------------------------------------------
def org_quality_score(org: Any = None, default: float = 50.0) -> float:
    """Normalise an org/team/coaching input to a 0-100 quality score.

    Accepts a number, a label, or a duck-typed object/dict with any of
    development_quality / dev_quality / coaching / facilities / staff
    fields (averaged when several are present).
    """
    if org is None or isinstance(org, (int, float, str)):
        return _score_0_100(org, default)
    fields = ("development_quality", "dev_quality", "coaching_quality",
              "coaching", "facilities", "development_staff", "staff_quality")
    scores: List[float] = []
    for name in fields:
        val = _get(org, (name,))
        if val is not None:
            scores.append(_score_0_100(val, default))
    if scores:
        return sum(scores) / len(scores)
    return _score_0_100(_get(org, ("quality", "rating", "overall")), default)


@dataclass
class OrgEffect:
    """What an organisation does to a prospect's trajectory."""
    quality: float               # 0-100
    ceiling_shift: float         # overall points added to realised ceiling
    curve_shift_years: float     # negative = reaches ceiling sooner
    speed_mult: float            # growth-speed multiplier
    bust_prob_mult: float        # multiplier on bust probability

    def to_dict(self) -> Dict[str, Any]:
        return {"quality": self.quality, "ceiling_shift": self.ceiling_shift,
                "curve_shift_years": self.curve_shift_years,
                "speed_mult": self.speed_mult,
                "bust_prob_mult": self.bust_prob_mult}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OrgEffect":
        return cls(quality=float(data["quality"]),
                   ceiling_shift=float(data["ceiling_shift"]),
                   curve_shift_years=float(data["curve_shift_years"]),
                   speed_mult=float(data["speed_mult"]),
                   bust_prob_mult=float(data["bust_prob_mult"]))


def org_effect(org: Any = None, archetype: str = "standard",
               goalie: bool = False) -> OrgEffect:
    """Effect of org development quality on one prospect.

    Neutral (50) is exactly zero.  Elite (90) adds ~+1.8 ceiling points
    to a standard prospect, poor (20) takes ~-1.3; late bloomers feel
    1.3x of that, early peaks 0.7x, goalies a further 1.15x (their
    development is more coach-dependent).  The curve also slides:
    good orgs get players to their ceiling sooner.
    """
    quality = org_quality_score(org)
    centred = (quality - 50.0) / 50.0                    # -1..1
    sens = ARCHETYPE_MODIFIERS.get(archetype, {}).get("org_sensitivity", 1.0)
    if goalie:
        sens *= 1.15
    return OrgEffect(
        quality=quality,
        ceiling_shift=2.2 * centred * sens,
        curve_shift_years=-0.8 * centred * sens,
        speed_mult=_clamp(1.0 + 0.20 * centred * sens, 0.7, 1.35),
        bust_prob_mult=_clamp(1.0 - 0.20 * centred, 0.75, 1.25),
    )


# ---------------------------------------------------------------------------
# Rushing harm: NHL minutes before readiness
# ---------------------------------------------------------------------------
def readiness(age: float, overall: float, goalie: bool = False) -> float:
    """0-1 NHL readiness from age and overall vs the ready bars.

    1.0 = at/above both bars (minutes are free).  Each overall point
    below the bar and each year below the ready age erode readiness;
    overall matters more -- a dominant 19-year-old is readier than a
    fringe 21-year-old.
    """
    kind = "goalie" if goalie else "skater"
    overall_deficit = max(0.0, READY_OVERALL[kind] - overall)
    age_deficit = max(0.0, READY_AGE[kind] - age)
    penalty = overall_deficit / 14.0 + age_deficit / 9.0
    return _clamp(1.0 - penalty, 0.0, 1.0)


@dataclass
class RushingAssessment:
    """Harm from one season of NHL exposure for an unready prospect."""
    readiness: float             # 0-1 at the time of exposure
    exposure: float              # 0-1: how much NHL hockey he actually got
    harm_points: float           # permanent ceiling points lost this season
    stall_years: float           # curve delay added, in years
    severity: str                # none / mild / moderate / severe

    def to_dict(self) -> Dict[str, Any]:
        return {"readiness": self.readiness, "exposure": self.exposure,
                "harm_points": self.harm_points,
                "stall_years": self.stall_years, "severity": self.severity}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RushingAssessment":
        return cls(readiness=float(data["readiness"]),
                   exposure=float(data["exposure"]),
                   harm_points=float(data["harm_points"]),
                   stall_years=float(data["stall_years"]),
                   severity=str(data["severity"]))


def _exposure(nhl_minutes: Optional[float], games: Optional[float],
              minutes_per_game: Optional[float], goalie: bool) -> float:
    """0-1 exposure from whichever minutes/games figures were supplied.

    A full NHL season for a skater is ~1100+ minutes; a goalie starter
    sees ~3000.  Exposure saturates -- the 1200th minute in over his
    head does not hurt more than the 800th.
    """
    total = None
    if nhl_minutes is not None:
        total = float(nhl_minutes)
    elif games is not None and minutes_per_game is not None:
        total = float(games) * float(minutes_per_game)
    elif games is not None:
        # Assume a sheltered role if only games are known.
        total = float(games) * (55.0 if goalie else 11.0)
    elif minutes_per_game is not None:
        total = float(minutes_per_game) * 60.0
    if total is None or total <= 0:
        return 0.0
    full = 3000.0 if goalie else 1100.0
    return _clamp(total / full, 0.0, 1.0)


def rushing_harm(age: float, overall: float,
                 nhl_minutes: Optional[float] = None,
                 games: Optional[float] = None,
                 minutes_per_game: Optional[float] = None,
                 goalie: bool = False,
                 org_quality: Any = None) -> RushingAssessment:
    """Ceiling harm from one season of NHL minutes before readiness.

    harm = 2.6 * (1-readiness)^1.3 * exposure, scaled 1.3x for goalies
    (getting shelled nightly is its own education, mostly bad) and
    softened up to 25% by an elite development org that shelters and
    supports him, worsened up to 25% by a poor one.  A ready player
    (readiness 1) or a player who barely plays (exposure ~0) is unharmed.
    Duck-typed season dicts/objects are accepted via ``season=`` in
    ``simulate_career``; here the numbers are explicit.
    """
    ready = readiness(age, overall, goalie)
    exposure = _exposure(nhl_minutes, games, minutes_per_game, goalie)
    harm = 2.6 * (1.0 - ready) ** 1.3 * exposure
    if goalie:
        harm *= 1.3
    if org_quality is not None:
        centred = (org_quality_score(org_quality) - 50.0) / 50.0
        harm *= 1.0 - 0.25 * centred
    harm = _clamp(harm, 0.0, MAX_RUSHING_HARM)
    severity = ("none" if harm < 0.15 else "mild" if harm < 0.75
                else "moderate" if harm < 1.75 else "severe")
    return RushingAssessment(readiness=ready, exposure=exposure,
                             harm_points=harm, stall_years=0.35 * harm,
                             severity=severity)


def _season_minutes(season: Any) -> Tuple[Optional[float], Optional[float],
                                          Optional[float]]:
    """(nhl_minutes, games, minutes_per_game) from a number/dict/object."""
    if season is None:
        return None, None, None
    if isinstance(season, (int, float)):
        return float(season), None, None
    minutes = _as_float(_get(season, ("nhl_minutes", "minutes", "toi",
                                      "time_on_ice")))
    games = _as_float(_get(season, ("nhl_games", "games", "gp",
                                    "games_played")))
    mpg = _as_float(_get(season, ("minutes_per_game", "toi_per_game",
                                  "avg_toi", "mpg")))
    return minutes, games, mpg


# ---------------------------------------------------------------------------
# Development profile: the hidden truth + belief + archetype for a prospect
# ---------------------------------------------------------------------------
@dataclass
class DevelopmentProfile:
    """One prospect's uncertainty state (hidden truth and scout belief)."""
    age: float = 18.0
    goalie: bool = False
    current_overall: float = 62.0
    true_ceiling: float = 82.0
    belief: Optional[ScoutBelief] = None
    archetype: str = "standard"
    ceiling_delta: float = 0.0       # archetype roll, realised-ceiling shift
    peak_age: float = 26.8
    org_quality: float = 50.0
    rushing_harm_points: float = 0.0  # cumulative, career to date
    stall_years: float = 0.0
    player_id: Any = None
    name: str = ""
    seed: Any = None

    @property
    def true_grade(self) -> str:
        return ceiling_to_grade(self.true_ceiling)

    @property
    def development_arc(self) -> str:
        """Existing game_classes arc this archetype rides on."""
        return self.archetype if self.archetype in ("late_bloomer",
                                                    "early_peak") \
            else "standard"

    @property
    def effective_ceiling(self) -> float:
        """Ceiling he is actually developing toward right now.

        True ceiling + archetype delta + org shift - rushing harm.
        The org term uses the profile's stored org quality; a later
        trade to a better/worse org changes the trajectory from there.
        """
        shift = org_effect(self.org_quality, self.archetype,
                           self.goalie).ceiling_shift
        return _clamp(self.true_ceiling + self.ceiling_delta + shift
                      - self.rushing_harm_points,
                      OVERALL_FLOOR, OVERALL_CEILING)

    def apply_rushing_season(self, season: Any = None,
                             nhl_minutes: Optional[float] = None,
                             games: Optional[float] = None,
                             minutes_per_game: Optional[float] = None,
                             age: Optional[float] = None,
                             overall: Optional[float] = None
                             ) -> RushingAssessment:
        """Record one NHL season's rushing harm on the profile."""
        if season is not None:
            m, g, mpg = _season_minutes(season)
            nhl_minutes = m if nhl_minutes is None else nhl_minutes
            games = g if games is None else games
            minutes_per_game = mpg if minutes_per_game is None \
                else minutes_per_game
        assessment = rushing_harm(
            self.age if age is None else age,
            self.current_overall if overall is None else overall,
            nhl_minutes=nhl_minutes, games=games,
            minutes_per_game=minutes_per_game, goalie=self.goalie,
            org_quality=self.org_quality)
        # Cumulative harm saturates at the cap; later seasons add less.
        room = max(0.0, MAX_RUSHING_HARM - self.rushing_harm_points)
        applied = min(assessment.harm_points, room)
        self.rushing_harm_points += applied
        self.stall_years += assessment.stall_years * (
            applied / assessment.harm_points if assessment.harm_points > 0
            else 0.0)
        return assessment

    def apply_to_player(self, player: Any) -> Any:
        """Write the uncertainty state onto a duck-typed player object.

        Sets ``development_uncertainty`` (the dict form),
        ``development_archetype`` and -- only if the player does not
        already carry one -- ``development_arc``.  Never touches the
        displayed/true potential grades: belief stays the scouts' story.
        """
        try:
            player.development_uncertainty = self.to_dict()
            player.development_archetype = self.archetype
            if not getattr(player, "development_arc", None):
                player.development_arc = self.development_arc
        except Exception:
            pass
        return player

    def to_dict(self) -> Dict[str, Any]:
        return {
            "age": self.age, "goalie": self.goalie,
            "current_overall": self.current_overall,
            "true_ceiling": self.true_ceiling,
            "belief": self.belief.to_dict() if self.belief else None,
            "archetype": self.archetype,
            "ceiling_delta": self.ceiling_delta,
            "peak_age": self.peak_age,
            "org_quality": self.org_quality,
            "rushing_harm_points": self.rushing_harm_points,
            "stall_years": self.stall_years,
            "player_id": self.player_id, "name": self.name,
            "seed": self.seed if isinstance(self.seed, (int, str, float))
                    else None,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DevelopmentProfile":
        belief = data.get("belief")
        return cls(
            age=float(data.get("age", 18.0)),
            goalie=bool(data.get("goalie", False)),
            current_overall=float(data.get("current_overall", 62.0)),
            true_ceiling=float(data.get("true_ceiling", 82.0)),
            belief=ScoutBelief.from_dict(belief) if belief else None,
            archetype=str(data.get("archetype", "standard")),
            ceiling_delta=float(data.get("ceiling_delta", 0.0)),
            peak_age=float(data.get("peak_age", 26.8)),
            org_quality=float(data.get("org_quality", 50.0)),
            rushing_harm_points=float(data.get("rushing_harm_points", 0.0)),
            stall_years=float(data.get("stall_years", 0.0)),
            player_id=data.get("player_id"),
            name=str(data.get("name", "")),
            seed=data.get("seed"),
        )


def create_profile(player: Any = None, *, age: Optional[float] = None,
                   goalie: Optional[bool] = None,
                   current_overall: Optional[float] = None,
                   true_ceiling: Optional[float] = None,
                   scout: Any = None, viewings: float = 1.0,
                   org: Any = None, draft_round: Optional[float] = None,
                   work_ethic: Any = None,
                   archetype: Optional[str] = None,
                   rng: Any = None) -> DevelopmentProfile:
    """Roll a full uncertainty profile for a prospect.

    Everything is optional and duck-typed: pass a player object/dict, or
    explicit numbers, or a mix (explicit wins).  If no true ceiling is
    known, it is drawn around the believed/displayed ceiling with the
    belief sigma -- i.e. the truth is sampled from what the scouts'
    belief implies, which is the honest prior.  Archetype, ceiling delta
    and peak age are rolled here (the hidden truth); org quality, when
    supplied, already bends the archetype probabilities.
    """
    r = _coerce_rng(rng)
    seed = rng if isinstance(rng, (int, str)) else None
    is_g = is_goalie(player) if goalie is None else bool(goalie)
    p_age = _player_age(player) if age is None else float(age)
    current = current_overall
    if current is None:
        current = _player_overall(player)
    if current is None:
        current = 58.0 if is_g else 62.0
    org_q = org_quality_score(org) if org is not None else 50.0
    if draft_round is None:
        draft_round = _as_float(_get(player, ("draft_round", "round")))
    if work_ethic is None:
        work_ethic = _get(player, ("work_ethic", "determination",
                                   "professionalism"))

    truth = true_ceiling
    if truth is None:
        truth = _player_true_ceiling(player)
    belief: Optional[ScoutBelief] = None
    if truth is None:
        believed = _player_believed_ceiling(player)
        if believed is None:
            believed = current + (26.0 if is_g else 20.0)
        sigma = belief_sigma(_scout_skill(scout), viewings, p_age, is_g)
        truth = _clamp(believed + r.gauss(0.0, sigma),
                       OVERALL_FLOOR, OVERALL_CEILING)
        belief = ScoutBelief(belief=believed, sigma=sigma,
                             scout_skill=_scout_skill(scout),
                             viewings=float(viewings), age=p_age, goalie=is_g)
    else:
        truth = _clamp(float(truth), OVERALL_FLOOR, OVERALL_CEILING)
        belief = scout_belief(truth, scout, viewings, p_age, is_g, rng=r)

    arch = archetype if archetype in ARCHETYPES else roll_archetype(
        r, goalie=is_g, draft_round=draft_round, work_ethic=work_ethic,
        org_quality=org_q if org is not None else None)
    mods = ARCHETYPE_MODIFIERS[arch]
    sd = mods["ceiling_delta_sd"] * (GOALIE_VARIANCE_MULT if is_g else 1.0)
    delta = r.gauss(mods["ceiling_delta_mean"], sd)
    return DevelopmentProfile(
        age=p_age, goalie=is_g, current_overall=float(current),
        true_ceiling=float(truth), belief=belief, archetype=arch,
        ceiling_delta=delta, peak_age=roll_peak_age(r, is_g, arch),
        org_quality=org_q,
        player_id=_get(player, ("player_id", "id")),
        name=str(_get(player, ("name", "full_name"), "") or ""),
        seed=seed,
    )


# ---------------------------------------------------------------------------
# Career simulation
# ---------------------------------------------------------------------------
@dataclass
class CareerSimulation:
    """Year-by-year realised trajectory for one profile."""
    trajectory: Dict[int, float] = field(default_factory=dict)  # age->overall
    peak_overall: float = 0.0
    peak_age: float = 0.0            # age at which the peak was reached
    true_ceiling: float = 0.0
    effective_ceiling: float = 0.0
    archetype: str = "standard"
    goalie: bool = False
    rushing_harm_points: float = 0.0

    @property
    def shortfall(self) -> float:
        """True ceiling minus realised peak (positive = fell short)."""
        return self.true_ceiling - self.peak_overall

    @property
    def busted(self) -> bool:
        return self.shortfall >= BUST_SHORTFALL

    @property
    def exceeded(self) -> bool:
        """Beat the true ceiling by 3+ (the gem outcome)."""
        return self.shortfall <= -3.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trajectory": {str(k): v for k, v in self.trajectory.items()},
            "peak_overall": self.peak_overall, "peak_age": self.peak_age,
            "true_ceiling": self.true_ceiling,
            "effective_ceiling": self.effective_ceiling,
            "archetype": self.archetype, "goalie": self.goalie,
            "rushing_harm_points": self.rushing_harm_points,
            "busted": self.busted,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CareerSimulation":
        return cls(
            trajectory={int(k): float(v)
                        for k, v in data.get("trajectory", {}).items()},
            peak_overall=float(data.get("peak_overall", 0.0)),
            peak_age=float(data.get("peak_age", 0.0)),
            true_ceiling=float(data.get("true_ceiling", 0.0)),
            effective_ceiling=float(data.get("effective_ceiling", 0.0)),
            archetype=str(data.get("archetype", "standard")),
            goalie=bool(data.get("goalie", False)),
            rushing_harm_points=float(data.get("rushing_harm_points", 0.0)),
        )


def simulate_career(profile: DevelopmentProfile, rng: Any = None,
                    until_age: int = 34,
                    org_quality: Any = None,
                    nhl_minutes_by_age: Optional[Dict[Any, Any]] = None
                    ) -> CareerSimulation:
    """Simulate a profile's career, season by season, to `until_age`.

    The trajectory follows the maturity curve anchored at the profile's
    current age/overall, converging on the effective ceiling at the
    rolled peak age, with mean-reverting yearly deviation (wider for
    goalies).  `org_quality` overrides the profile's org for the whole
    run (paired elite-vs-poor comparisons).  `nhl_minutes_by_age` maps
    age -> minutes (or a season dict/object); unready seasons accrue
    rushing harm that lowers the ceiling and delays the curve from that
    season on.  The profile itself is not mutated.
    """
    r = _coerce_rng(rng)
    org_q = profile.org_quality if org_quality is None \
        else org_quality_score(org_quality)
    effect = org_effect(org_q, profile.archetype, profile.goalie)
    start_age = int(math.floor(profile.age))
    start_overall = profile.current_overall
    harm = profile.rushing_harm_points
    stall = profile.stall_years

    def effective_ceiling() -> float:
        return _clamp(profile.true_ceiling + profile.ceiling_delta
                      + effect.ceiling_shift - harm,
                      OVERALL_FLOOR, OVERALL_CEILING)

    minutes_map: Dict[int, Any] = {}
    if nhl_minutes_by_age:
        for key, val in nhl_minutes_by_age.items():
            try:
                minutes_map[int(key)] = val
            except (TypeError, ValueError):
                continue

    trajectory: Dict[int, float] = {}
    deviation = 0.0
    dev_sd = 1.05 if profile.goalie else 0.70
    peak_overall = -1.0
    peak_age_at = float(start_age)
    current = start_overall

    for age in range(start_age, int(until_age) + 1):
        # Rushing exposure this season is judged on who he is *now*.
        if age in minutes_map:
            m, g, mpg = _season_minutes(minutes_map[age])
            assessment = rushing_harm(age, current, nhl_minutes=m, games=g,
                                      minutes_per_game=mpg,
                                      goalie=profile.goalie,
                                      org_quality=org_q)
            room = max(0.0, MAX_RUSHING_HARM - harm)
            applied = min(assessment.harm_points, room)
            harm += applied
            if assessment.harm_points > 0:
                stall += assessment.stall_years * applied \
                    / assessment.harm_points

        ceiling = effective_ceiling()
        if age <= profile.peak_age:
            # Curve position, delayed by rushing stall and slid by org.
            curve_age = age - stall - effect.curve_shift_years
            f_now = growth_fraction(curve_age, profile.goalie,
                                    profile.archetype)
            f_start = growth_fraction(start_age - stall
                                      - effect.curve_shift_years,
                                      profile.goalie, profile.archetype)
            f_peak = growth_fraction(profile.peak_age - stall
                                     - effect.curve_shift_years,
                                     profile.goalie, profile.archetype)
            denom = max(1e-6, f_peak - f_start)
            frac = _clamp((f_now - f_start) / denom, 0.0, 1.0)
            expected = start_overall + (ceiling - start_overall) * frac
        else:
            # Post-peak decline, steepening with age; goalies hold longer.
            years_past = age - profile.peak_age
            decline_rate = 0.55 if profile.goalie else 0.75
            expected = ceiling - decline_rate * years_past \
                - 0.06 * years_past * years_past
            expected = max(OVERALL_FLOOR, expected)

        # Yearly deviation: surge/stall years, mean-reverting.  Drawn
        # every season regardless of branch so paired comparisons with
        # the same seed stay aligned.
        deviation = deviation * 0.6 + r.gauss(0.0, dev_sd)
        if age == start_age:
            current = start_overall
            deviation = 0.0
        else:
            current = _clamp(expected + deviation,
                             OVERALL_FLOOR, OVERALL_CEILING)
        trajectory[age] = current
        if current > peak_overall:
            peak_overall = current
            peak_age_at = float(age)

    return CareerSimulation(
        trajectory=trajectory, peak_overall=peak_overall,
        peak_age=peak_age_at, true_ceiling=profile.true_ceiling,
        effective_ceiling=effective_ceiling(),
        archetype=profile.archetype, goalie=profile.goalie,
        rushing_harm_points=harm,
    )


def simulate_prospect(rng: Any = None, *, age: float = 18.0,
                      goalie: bool = False,
                      current_overall: Optional[float] = None,
                      true_ceiling: float = 84.0,
                      org_quality: Any = None,
                      nhl_minutes_by_age: Optional[Dict[Any, Any]] = None,
                      until_age: int = 34) -> Tuple[DevelopmentProfile,
                                                     CareerSimulation]:
    """One-shot convenience: roll a profile and simulate its career.

    A single seeded RNG stream drives both, so simulate_prospect(seed)
    is fully reproducible -- the Monte Carlo workhorse.
    """
    r = _coerce_rng(rng)
    profile = create_profile(age=age, goalie=goalie,
                             current_overall=current_overall,
                             true_ceiling=true_ceiling,
                             org=org_quality, rng=r)
    career = simulate_career(profile, rng=r, until_age=until_age,
                             nhl_minutes_by_age=nhl_minutes_by_age)
    return profile, career
