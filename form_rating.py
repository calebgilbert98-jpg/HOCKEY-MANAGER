# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Form rating (PD-14): one explainable definition, user + AI.

A player's form is the SIMPLE AVERAGE of his last 5 game ratings.
Each game rating is shown out of 10 with a star (e.g. "7.2 \u2605"):
the stored per-game grade ledger (``recent_game_grades``, 0-100,
written by mesh_system.record_performance at the final whistle)
divided by 10. 5.0 \u2605 means he met expectation that night --
skaters are graded on points vs role expectation, goalies on save%
vs the .905 league line (see mesh_system.compute_skater_game_grade
and the goalie branch of record_performance).

Visible-info only: the ledger is public game performance. This
module reads nothing else -- no attributes, no potential, no hidden
mesh_form state -- so the user, AI trade valuation and AI deployment
all judge form from exactly the same numbers the roster shows.
Clean-room: original code/text, no third-party assets.
"""
from __future__ import annotations

WINDOW = 5  # games in the form average (PD-14: simple avg, last 5)


def game_ratings(player, window=WINDOW):
    """Last `window` game ratings out of 10, oldest -> latest.

    Empty list when he has no graded games yet. Never raises;
    non-numeric ledger entries are skipped, values clamped 0-10.
    """
    try:
        grades = getattr(player, "recent_game_grades", None) or []
        vals = [max(0.0, min(100.0, float(g))) / 10.0
                for g in grades if isinstance(g, (int, float))
                and not isinstance(g, bool)]
    except Exception:
        return []
    return [round(v, 1) for v in vals[-int(window):]] if window else []


def form_average(player, window=WINDOW):
    """Simple average of the last `window` game ratings (/10),
    or None when there are no graded games. Never raises."""
    ratings = game_ratings(player, window)
    if not ratings:
        return None
    return round(sum(ratings) / len(ratings), 1)


def form_band(avg):
    """'hot' / 'steady' / 'cold' for a form average (/10) or None.
    Thresholds are the old 0-100 roster bands divided by 10
    (>=65 hot, <=45 cold), so colours did not silently retune."""
    if avg is None:
        return None
    if avg >= 6.5:
        return "hot"
    if avg <= 4.5:
        return "cold"
    return "steady"


def form_label(player):
    """Roster cell text: '7.2 \u2605', or None with no graded games."""
    avg = form_average(player)
    return None if avg is None else f"{avg:.1f} \u2605"


def form_explanation(player):
    """Tooltip / panel text: every game rating in the average plus
    how the number is made, so anyone can recompute it by hand."""
    ratings = game_ratings(player)
    if not ratings:
        return ("Form: no graded games yet \u2014 form is the simple "
                "average of his last 5 game ratings (\u2605 /10) "
                "once he plays.")
    avg = sum(ratings) / len(ratings)
    each = " \u00b7 ".join(f"{r:.1f}" for r in ratings)
    return (f"Form {avg:.1f} \u2605 \u2014 simple average of his last "
            f"{len(ratings)} game rating{'s' if len(ratings) != 1 else ''} "
            f"(oldest \u2192 latest: {each}). Each game is rated /10: "
            f"5.0 = met expectation (points vs role expectation; "
            f"goalies: save% vs .905).")


def form01(player):
    """Form on -1 (cold) .. +1 (hot) for AI consumers, derived ONLY
    from the visible last-5 average: 5.0 \u2605 -> 0, 7.5 -> +1,
    2.5 -> -1, clamped. 0.0 (neutral) with no graded games, so AI
    never acts on form it cannot see. Never raises."""
    avg = form_average(player)
    if avg is None:
        return 0.0
    return max(-1.0, min(1.0, (avg - 5.0) / 2.5))
