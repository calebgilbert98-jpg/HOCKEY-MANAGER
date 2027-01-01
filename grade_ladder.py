# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Single source of truth for potential-grade labels (fresh-audit lane B).

The grade-label bug class: valuation tables keyed only by bare letters
(``{"A": ..., "B": ..., "C": ..., "D": ..., "F": ...}``) silently gave
every ``+``/``-`` grade the table's default -- usually the F value -- so
an A+ prospect was worth the same as an F and less than an identical A
in trades, extensions, signing desire and draft generation.

Every grade-keyed table must either define all twelve rungs or be built
with :func:`table_from_anchors`, which interpolates/extrapolates
linearly in ladder rank from the anchors given.  With monotonic anchors
the result is monotonic by construction; :func:`is_monotonic` lets
tests prove it instead of trusting it.

Ladder mirrors ``Player.POTENTIAL_LADDER`` (game_classes) exactly:
F, D, D+, C-, C, C+, B-, B, B+, A-, A, A+  (no D-, no F+/F-).
Import-light on purpose: no game imports, safe from any module.
"""

from functools import lru_cache

#: Best -> worst.
GRADES = ("A+", "A", "A-", "B+", "B", "B-",
          "C+", "C", "C-", "D+", "D", "F")

#: Worst -> best; identical to Player.POTENTIAL_LADDER.
LADDER = tuple(reversed(GRADES))

_RANK = {g: i for i, g in enumerate(LADDER)}  # F=0 .. A+=11


def normalize_grade(grade, default=None):
    """Canonical grade string, or ``default`` if not a ladder grade.

    Tolerates case/whitespace noise (``" a+ "``, ``"A +"``).  Unknown
    labels (``""``, ``None``, ``"E"``, ``"D-"``) are NOT guessed into a
    neighbouring rung -- callers decide what unknown means.
    """
    if grade is None:
        return default
    g = str(grade).strip().upper().replace(" ", "")
    return g if g in _RANK else default


def is_grade(grade) -> bool:
    return normalize_grade(grade) is not None


def grade_rank(grade, default=-1) -> int:
    """Ladder rank, higher is better: F=0 .. A+=11. Unknown -> default."""
    g = normalize_grade(grade)
    return _RANK[g] if g is not None else default


def grade_at_rank(rank) -> str:
    """Grade at a (clamped) ladder rank: 0 -> F, 11 -> A+."""
    r = max(0, min(len(LADDER) - 1, int(rank)))
    return LADDER[r]


def shift_grade(grade, steps, default=None):
    """Grade ``steps`` rungs up (positive) or down, clamped at the ends."""
    g = normalize_grade(grade)
    if g is None:
        return default
    return grade_at_rank(_RANK[g] + int(steps))


def table_from_anchors(anchors):
    """Full 12-grade table interpolated from ``anchors`` by ladder rank.

    ``anchors`` maps grade -> value for any subset of rungs (typically
    the bare letters).  Missing rungs interpolate linearly in rank
    between the nearest anchors; rungs beyond the end anchors
    extrapolate with the nearest segment's slope (so A+ > A when the
    A->B slope is positive).  Anchor values are preserved exactly.
    Monotonic anchors in, monotonic table out.
    """
    pts = sorted(
        (_RANK[ng], float(v))
        for g, v in (anchors or {}).items()
        if (ng := normalize_grade(g)) is not None
    )
    if not pts:
        raise ValueError("table_from_anchors needs at least one grade anchor")
    if len(pts) == 1:
        return {g: pts[0][1] for g in GRADES}
    out = {}
    for g in GRADES:
        r = _RANK[g]
        if r <= pts[0][0]:
            (r0, v0), (r1, v1) = pts[0], pts[1]
        elif r >= pts[-1][0]:
            (r0, v0), (r1, v1) = pts[-2], pts[-1]
        else:
            for (r0, v0), (r1, v1) in zip(pts, pts[1:]):
                if r0 <= r <= r1:
                    break
        out[g] = v0 + (v1 - v0) * (r - r0) / (r1 - r0)
    return out


@lru_cache(maxsize=256)
def _full_table(anchors):
    return table_from_anchors(dict(anchors))


def grade_value(grade, table, default=None):
    """Value for ``grade`` from a full or anchor table.

    Full tables hit directly; anchor tables (bare letters only) are
    interpolated via :func:`table_from_anchors` so a +/- grade can
    never fall through to a bare-letter default again.  Unknown grade
    labels return ``default`` -- never a guessed rung's value.
    """
    g = normalize_grade(grade)
    if g is None or not table:
        return default
    if g in table:
        return table[g]
    try:
        # Keyed on the contents, so a caller may still edit its table.
        return _full_table(tuple(table.items()))[g]
    except (ValueError, TypeError):
        return default


def is_monotonic(table, strict=False) -> bool:
    """True when values are non-increasing A+ -> F (strict: decreasing).

    Missing rungs are interpolated from the anchors first, exactly as
    :func:`grade_value` reads them.  A table with no usable anchor fails.
    """
    try:
        full = table_from_anchors(table)
    except (ValueError, TypeError, AttributeError):
        return False
    vals = [full[g] for g in GRADES]
    if strict:
        return all(a > b for a, b in zip(vals, vals[1:]))
    return all(a >= b for a, b in zip(vals, vals[1:]))
