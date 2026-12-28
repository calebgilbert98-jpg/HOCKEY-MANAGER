"""World detail levels: the one honest list, shared by setup + settings.

The engine has exactly two real paths per league (game_manager
_sim_game_guaranteed): 'full' runs the event-by-event batch sim,
anything else runs the lightweight sim. The setup wizard used to offer
a third level, 'scores', which silently ran the identical lightweight
path as 'quick' -- a lying choice. 'scores' is no longer offered;
normalize_level() maps it (and any unknown value from old saves /
configs) to 'quick', which is what it always did.

Estimated speeds are measured, not invented: qa_promptpack_laneD
timing_probe.py, paired 14 sim days (2026-10-25..11-08, in-season,
98 games) from the same copied career save on the dev VM, NHL at the
level under test + AHL quick (CPU seconds per sim day, process_time;
wall clock was contended by parallel lanes). Full mean 6.07 /
median 5.78; Quick mean 2.04 / median 1.75 -- about 3x. Preseason
games always run lightweight, so preseason days cost ~1.1 either way.
A player's PC will differ; the relative gap is the point.
"""

# (value, short label, what it does, estimated speed shown to player)
LEVELS = [
    ("full", "Full",
     "Event-by-event sim for every game in this league",
     "slowest — richest stats/box scores"),
    ("quick", "Quick",
     "Lightweight sim: scores, standings and player stats",
     "fast — recommended for leagues you don't watch"),
]

VALUES = [v for v, _l, _d, _s in LEVELS]

# Measured on the dev VM (see module docstring); filled from
# qa_promptpack_laneD/timing_*.log RESULT lines. CPU s/sim-day.
MEASURED_CPU_S_PER_DAY = {"full": 6.1, "quick": 2.0}


def normalize_level(value):
    """Map any stored/configured value to a real engine level."""
    v = str(value or "").strip().lower()
    return v if v in VALUES else "quick"


def normalize_detail(detail):
    """Normalize a {league: level} dict; non-dict -> {}."""
    if not isinstance(detail, dict):
        return {}
    return {str(k): normalize_level(v) for k, v in detail.items()}


def picker_label(value):
    """Short combo-box label with the estimated speed included.

    Kept short on purpose: a long label sets the combo's minimum
    width and clipped the setup screen's team grid at 1280px
    (lane D drive). The full description lives in estimate_note().
    """
    short = {"full": "Full — event-by-event (slowest)",
             "quick": "Quick — lightweight (fast)"}
    if value not in short:
        return str(value)
    est = MEASURED_CPU_S_PER_DAY.get(value)
    if est:
        return f"{short[value]} · est. ~{est:g}s CPU/sim day"
    return short[value]


def estimate_note():
    """One-line explanation shown under the pickers."""
    full = MEASURED_CPU_S_PER_DAY.get("full")
    quick = MEASURED_CPU_S_PER_DAY.get("quick")
    if full and quick:
        ratio = full / quick if quick else 0
        return (f"Estimated speed (measured on the dev rig, your PC "
                f"will differ): Full ~{full:g}s CPU per sim day vs "
                f"Quick ~{quick:g}s"
                + (f" — Full costs about {ratio:.1f}x Quick." if ratio >= 1.2
                   else " — the gap is small; most day cost is league "
                        "upkeep either way."))
    return ("Full sims every game event-by-event; Quick uses the "
            "lightweight sim. Full is slower per sim day.")
