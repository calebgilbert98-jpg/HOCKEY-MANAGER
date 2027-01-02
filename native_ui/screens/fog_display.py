"""Honest display helpers for roster / lines / scouting (beta11 lane K).

Tester defects 8-10 (2026-12-26): exact POT numbers and exact unscouted
OVR presented as fact, internal slot codes (PP1_LW) leaking into the UI,
morale shown as identical fake-precision numbers.

Rules here:
- Potential is a scout belief band (potential_bands.scout_belief, which
  by contract never reads the sealed roll), never the exact internal
  ``player.potential`` ceiling.
- Overall for anyone outside your own organization is a range around
  the scout belief, width from belief confidence -- never a single
  exact-looking number. Own players stay exact (you see them daily).
- Slot ids are internal keys; humans get words.
- Morale is a word (EHM-style); the exact seeded number lives in the
  tooltip, because at career start it is a constant seed (70), not a
  measured difference between players.
"""
import logging
import re

_logger = logging.getLogger(__name__)

def archetype_label(player):
    """Prominent, canonical player archetype for roster/lines.

    One source (player_archetypes.get_archetype) so roster, edit-lines
    cards, overview and picker never disagree. Own-club identity, not
    a fog leak: archetype is how he plays, visible on the ice.
    """
    try:
        from player_archetypes import get_archetype
        return str(get_archetype(player) or "—")
    except Exception:
        _logger.exception("archetype_label failed")
        return str(getattr(player, "archetype", "") or "—")

#: Neutral prior centre when the belief machinery itself fails.  The
#: league median overall is ~73 and the age/status prior centres in
#: scouting_profiles sit in the high-60s/low-70s; 70 is the planner's
#: neutral prior too.  Fail-closed means showing this wide, honest
#: range -- never the player's exact overall.
_NEUTRAL_PRIOR_OVR = 70.0
#: Worst-scout shrinkage (JPA-1 anchor k=0.55): the widest honest range.
_FALLBACK_CONFIDENCE = 0.55

# ---------------------------------------------------------------------------
# potential band
# ---------------------------------------------------------------------------

def pot_band(player, team=None):
    """(text, sort_key, tooltip) -- e.g. ('B 76-84', 80.0, belief line).

    Per-perceiver (pass-2 lane C): the band is centred on the
    perceiving club's own belief grade (filed report /
    scout_belief_grades entry) when it has one, shifted from the
    public-consensus centre scout_belief builds; scout/report are
    passed through so quality/viewings narrow the width (previously
    bare pot_band(p) everywhere meant JPP/viewings did nothing).
    No team = public consensus band."""
    grade = str(getattr(player, "potential_grade", "") or "").strip()
    try:
        from scouting_profiles import perceived_potential_grade as _ppg
        grade = _ppg(player, team=team) or grade
    except Exception:
        _logger.exception("pot_band: perceived grade failed for %s",
                          getattr(player, "full_name", "?"))
    # Age-aware veteran ceiling, applied here too so the raw-grade
    # fallback above can never resurrect a 27+ A+ the perceived read
    # capped (idempotent when perceived already capped it). The
    # band-centre shift below then moves the numeric band down with
    # the capped grade, so text and range stay one story.
    try:
        from scouting_profiles import age_aware_potential_grade as _aapg
        grade = _aapg(player, grade, team=team) or grade
    except Exception:
        _logger.exception("pot_band: age-aware grade failed for %s",
                          getattr(player, "full_name", "?"))
    try:
        import potential_bands as _pb
        _scout = _report = None
        if team is not None:
            try:
                import scout_perception as _sp
                _scout, _report = _sp.resolve_tab_scout(team, player)
            except Exception:
                _logger.exception("pot_band: scout resolve failed")
        belief = _pb.scout_belief(player, scout=_scout, report=_report)
        lo, hi, lean = belief["low"], belief["high"], belief["lean"]
        # Shift consensus-centred band to the perceiver's belief centre.
        try:
            _cons = str(getattr(player, "potential_grade", "")
                        or "").strip().upper()
            if grade and _cons and grade != _cons:
                _delta = _pb.grade_cap(grade) - _pb.grade_cap(_cons)
                lo = max(52.0, min(94.0, lo + _delta))
                hi = max(52.0, min(94.0, hi + _delta))
                lean = max(lo, min(hi, lean + _delta))
        except Exception:
            _logger.exception("pot_band: belief-centre shift failed")
        # Lean grade, not the raw potential_grade: the band is centred
        # on the displayed grade, so pairing it with a different raw
        # grade read as "C- 67-79" (grade outside its own band).
        lean_grade = grade or belief.get("lean_grade")
        text = (f"{lean_grade} {lo:.0f}–{hi:.0f}" if lean_grade
                else f"{lo:.0f}–{hi:.0f}")
        _cons_tip = str(getattr(player, "potential_grade", "")
                        or "").strip().upper()
        if grade and _cons_tip and grade != _cons_tip:
            # Belief text is centred on the raw consensus grade; when
            # the perceiver/veteran cap moved the grade, quoting it
            # would claim the old ceiling (A+ lean under an A- band).
            tip = ("Scout potential band (not an exact ceiling): "
                   f"remaining ceiling {text} at his age. "
                   + _pb.explain_line())
        else:
            tip = ("Scout potential band (not an exact ceiling): "
                   + belief["text"] + ". " + _pb.explain_line())
        return text, float(lean), tip
    except Exception:
        # Fail closed + loud in the log: show only the displayed grade
        # (card-visible, not sealed truth) and sort by its ladder rank
        # instead of a plausible-looking 0.0 that buries A+ prospects.
        _logger.exception("pot_band: scout belief failed for %s",
                          getattr(player, "full_name", "?"))
        try:
            from grade_ladder import grade_rank
            sort_key = 55.0 + 3.0 * max(0, grade_rank(grade, 0))
        except Exception:
            sort_key = 55.0
        return (grade or "—"), sort_key, \
            "Scout potential band unavailable — grade only."


# ---------------------------------------------------------------------------
# overall estimate (fog range)
# ---------------------------------------------------------------------------

def ovr_estimate(player, team=None):
    """(text, belief, half_width, exact).

    Own players / fog off: exact single number. Everyone else: a range
    whose half-width tracks the belief noise (sigma ~ (1-k)*28 across
    the JPA anchors in scouting_profiles), so a poor scout literally
    shows a wider range than an elite one, and filed viewings narrow it.
    """
    try:
        from scouting_profiles import displayed_overall, belief_confidence
        belief = float(displayed_overall(player, team))
        k = float(belief_confidence(player, team))
    except Exception:
        # Fail CLOSED (fresh-audit lane B): the old fallback returned
        # player.overall_rating() with k=1.0, so a scouting-profiles
        # failure silently leaked the exact sealed overall as an
        # "exact" display.  Now: card-visible age/status prior centre
        # (belief_prior_mu reads no sealed attributes) or the neutral
        # prior, at worst-scout confidence -- a wide honest range,
        # never exact, never truth.
        _logger.exception(
            "ovr_estimate: belief failed for %s; showing neutral prior",
            getattr(player, "full_name", "?"))
        try:
            from scouting_profiles import belief_prior_mu
            belief = float(belief_prior_mu(player))
        except Exception:
            belief = _NEUTRAL_PRIOR_OVR
        k = _FALLBACK_CONFIDENCE
    if k >= 0.999:
        return str(int(round(belief))), belief, 0, True
    half = max(2, int(round((1.0 - k) * 28.0)))
    lo = max(1, int(round(belief)) - half)
    hi = min(99, int(round(belief)) + half)
    return f"{lo}–{hi}", belief, half, False


def ovr_estimate_tip(player, team=None):
    text, _belief, half, exact = ovr_estimate(player, team)
    if exact:
        return "Overall (your own player — exact)."
    return (f"Scout estimate {text}: your staff's read, ±{half}. "
            "Assign a scout and file viewings to narrow the range.")


# ---------------------------------------------------------------------------
# morale word
# ---------------------------------------------------------------------------

def morale_word(v):
    try:
        v = float(v)
    except Exception:
        return "—"
    if v >= 80:
        return "Elated"
    if v >= 60:
        return "Happy"
    if v >= 40:
        return "Content"
    if v >= 20:
        return "Unhappy"
    return "Angry"


def morale_tip(v, unvaried=False):
    word = morale_word(v)
    base = f"Morale: {word} ({int(round(float(v or 0)))}/100). "
    if unvaried:
        base += ("The whole room starts at the same seeded level; morale "
                 "differentiates as results, role, ice time and room "
                 "events land. Shown as a word, not fake precision.")
    else:
        base += "Moves with results, role, ice time and room events."
    return base


# ---------------------------------------------------------------------------
# human slot labels (internal ids never reach the screen)
# ---------------------------------------------------------------------------

_ES = {"LW": "Left Wing", "C": "Center", "RW": "Right Wing"}
_UNIT = {"PP1": "Power Play 1", "PP2": "Power Play 2",
         "PK1": "Penalty Kill 1", "PK2": "Penalty Kill 2"}


def slot_label(slot_id):
    """'LW1' -> 'Line 1 · Left Wing'; 'PP1_D1' -> 'Power Play 1 · Left Defense';
    'PK1_F2' -> 'Penalty Kill 1 · Forward 2'; 'D3' -> 'Pair 2 · Left Defense';
    'G1' -> 'Starting Goalie'."""
    s = str(slot_id or "")
    m = re.match(r"^(LW|C|RW)(\d+)$", s)
    if m:
        return f"Line {m.group(2)} · {_ES[m.group(1)]}"
    m = re.match(r"^D(\d+)$", s)
    if m:
        n = int(m.group(1))
        return f"Pair {(n + 1) // 2} · {'Left' if n % 2 else 'Right'} Defense"
    if s == "G1":
        return "Starting Goalie"
    if s == "G2":
        return "Backup Goalie"
    m = re.match(r"^(PP\d|PK\d)_(LW|C|RW|D\d+|F\d+)$", s)
    if m:
        unit = _UNIT.get(m.group(1), m.group(1))
        pos = m.group(2)
        if pos in _ES:
            what = _ES[pos]
        elif pos.startswith("D"):
            what = f"{'Left' if int(pos[1:]) % 2 else 'Right'} Defense"
        else:
            what = f"Forward {pos[1:]}"
        return f"{unit} · {what}"
    return s.replace("_", " ")


def slot_short(slot_id):
    """Compact human label for overview cells: 'LW', 'Left D', 'Fwd 1'."""
    s = str(slot_id or "")
    m = re.match(r"^(LW|C|RW)\d+$", s)
    if m:
        return m.group(1)
    m = re.match(r"^D(\d+)$", s)
    if m:
        return "Left D" if int(m.group(1)) % 2 else "Right D"
    if s == "G1":
        return "Starter"
    if s == "G2":
        return "Backup"
    m = re.match(r"^(?:PP\d|PK\d)_(LW|C|RW|D\d+|F\d+)$", s)
    if m:
        pos = m.group(1)
        if pos in _ES:
            return pos
        if pos.startswith("D"):
            return "Left D" if int(pos[1:]) % 2 else "Right D"
        return f"Fwd {pos[1:]}"
    return s.replace("_", " ")


def unit_title(tab_id):
    return {"line1": "Line 1", "line2": "Line 2", "line3": "Line 3",
            "line4": "Line 4", "pp1": "Power Play 1", "pp2": "Power Play 2",
            "pk1": "Penalty Kill 1", "pk2": "Penalty Kill 2",
            "goalies": "Goalies",
            "overview": "Overview"}.get(str(tab_id or ""), str(tab_id or ""))


# ---------------------------------------------------------------------------
# projected TOI (labelled projection; actual avg_toi wins when it exists)
# ---------------------------------------------------------------------------

# Projected deployment must add up: one man per position is on the
# ice for the whole 60, so every position column sums to 60:00 and
# line/pair partners (who play together) carry equal minutes. The
# old table summed LW 59 / C 63 / LD 60 / RD 57 with pair partners
# a minute apart -- arithmetic no real deployment can produce.
_PROJ_TOI = {
    "LW1": "19:00", "C1": "19:00", "RW1": "19:00",
    "LW2": "17:00", "C2": "17:00", "RW2": "17:00",
    "LW3": "14:00", "C3": "14:00", "RW3": "14:00",
    "LW4": "10:00", "C4": "10:00", "RW4": "10:00",
    "D1": "24:00", "D2": "24:00", "D3": "20:00", "D4": "20:00",
    "D5": "16:00", "D6": "16:00", "G1": "60:00", "G2": "0:00",
}
_PROJ_TOI_UNIT = {"PP1": "3:30", "PP2": "2:00", "PK1": "2:30", "PK2": "1:30"}


def _actual_toi(player):
    raw = str(getattr(player, "avg_toi", "") or "").strip()
    gp = int(getattr(player, "games_played", 0) or 0)
    if gp > 0 and raw and raw not in ("0:00", "00:00"):
        return raw
    return ""


def toi_display(player, slot_id):
    """(text, is_actual) -- actual season avg TOI when recorded, else a
    labelled projection for the slot (preseason there is no actual)."""
    actual = _actual_toi(player)
    if actual:
        return actual, True
    s = str(slot_id or "")
    if s in _PROJ_TOI:
        return _PROJ_TOI[s], False
    m = re.match(r"^(PP\d|PK\d)_", s)
    if m:
        return _PROJ_TOI_UNIT.get(m.group(1), "—"), False
    return "—", False


# ---------------------------------------------------------------------------
# chemistry (real line_chemistry fit, not a made-up number)
# ---------------------------------------------------------------------------

def chemistry(players, situation="ev", team=None):
    """(score_0_100, hook, why) from line_chemistry.unit_efficiency."""
    unit = [p for p in (players or []) if p is not None]
    if len(unit) < 2:
        return None, "incomplete", "Dress the full unit to read chemistry."
    try:
        import line_chemistry as _lc
        rep = _lc.unit_efficiency(unit, situation=situation, team=team,
                                  detail=True)
        # How their styles fit, and how these men know each other.
        import pair_chemistry as _pc
        score = rep.fit01 * 100 + 30 * (_pc.unit_spark(unit) - _pc.USUAL)
        score = int(round(max(0, min(100, score))))
        hook = next(h for floor, _w, h in CHEM_BANDS if score >= floor)
        return score, hook, _pc.words(unit) or rep.why
    except Exception:
        _logger.exception("chemistry: unit_efficiency failed")
        return None, "unavailable", "Chemistry read unavailable."


# ONE band table for score word, engine hook and bar ticks. The
# word used 75/62/50/38 while line_chemistry._story_for hooks at
# 72/58/42, so a 60 read "Ordinary (gelling)" and its why-line
# called the same unit gelling -- two truths on one strip. Bands
# now mirror the engine hook thresholds exactly.
CHEM_BANDS = ((72, "Excellent", "electric"),
              (58, "Good", "gelling"),
              (42, "Ordinary", "ordinary"),
              (0, "Poor", "disjointed"))


def chemistry_word(score):
    if score is None:
        return "—"
    for floor, word, _hook in CHEM_BANDS:
        if score >= floor:
            return word
    return "Poor"


def leadership_word(v):
    """Leadership as a band word, never the exact sealed number
    (85+ is the engine's elite anchor, captaincy_growth)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if v >= 85:
        return "Elite"
    if v >= 75:
        return "Strong"
    if v >= 65:
        return "Solid"
    if v >= 50:
        return "Average"
    return "Quiet"
