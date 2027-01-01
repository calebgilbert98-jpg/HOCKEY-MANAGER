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

from world_leagues import MORE_LEAGUES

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
    # "enhanced" is how a save stores Full for a league (ECHL, KHL) that
    # can be either managed in or left to the background world.
    if v == "enhanced":
        return "full"
    return v if v in VALUES else "quick"


def normalize_detail(detail):
    """Normalize a {league: level} dict; non-dict -> {}.

    Playable leagues (NHL/AHL) use full/quick; prospect
    leagues (below) use enhanced/view_only/background and must NOT be
    clobbered to 'quick' by the playable normalizer -- that was the
    lying-choice bug class this module exists to prevent.
    """
    if not isinstance(detail, dict):
        return {}
    out = {}
    for k, v in detail.items():
        key = str(k)
        out[key] = (normalize_prospect_level(v)
                    if key in PROSPECT_LEAGUES else normalize_level(v))
    return out


# ---------------------------------------------------------------------------
# Prospect-league detail (EHM-style, lane E v102; Caleb: "Yeah do it
# that style"). The junior/college/European/minor leagues that produce
# prospects run at one of three detail levels, per league:
#
#   enhanced   -- full sim: daily fixtures, game-by-game results,
#                 standings, playoffs/brackets, awards, Memorial Cup,
#                 club-form context into development, and per-game
#                 stat lines for every tracked prospect in the league
#                 (pipeline_leagues + pipeline_live daily paths).
#   view_only  -- EHM "View Only": the league is alive and browsable
#                 (standings snapshot, champion, tracked-prospect
#                 stats) but nothing is simmed game-by-game. Player
#                 stats/development accrue in one weekly aggregate
#                 batch; the table is a deterministic strength-based
#                 snapshot recomputed on read. Default for every
#                 prospect league.
#   background -- stats/development still accrue weekly (prospects
#                 must develop), but no table is maintained or shown
#                 and club context is neutral. Cheapest.
#
# Values live in the same gm.sim_detail dict as NHL/AHL full/quick
# (setup wizard + Settings > Simulation write it; the career save
# persists it). Resolution order in prospect_detail_for(): explicit
# sim_detail entry > league revolutionary_state override (headless /
# MP host) > view_only default.
# ---------------------------------------------------------------------------

PROSPECT_LEVELS = [
    ("enhanced", "Enhanced",
     "Full sim: daily fixtures, results, playoffs, awards, "
     "game-by-game prospect stats",
     "slowest — richest league"),
    ("view_only", "View Only",
     "Standings + prospect stats/development, updated weekly; "
     "no game-by-game sim",
     "fast — recommended default"),
    ("background", "Background",
     "Prospect stats/development only; no standings maintained",
     "fastest"),
]

PROSPECT_VALUES = [v for v, _l, _d, _s in PROSPECT_LEVELS]

# Every league pipeline_leagues can run. Keep in sync with
# pipeline_leagues.LEAGUES (test_prospect_world_laneE pins the sync).
PROSPECT_LEAGUES = (
    "OHL", "WHL", "QMJHL", "USHL", "CJHL", "NAHL",          # junior NA
    "NCAA",                                                  # college
    "J20", "U20FIN", "MHL", "CZE-U20",                       # junior Euro
    "SHL", "Liiga", "KHL", "NL", "DEL", "CZE", "SVK", "ICEHL",
    "Allsvenskan", "Mestis", "VHL",                          # pro Euro
    "ECHL",                                                  # minor NA
) + tuple(MORE_LEAGUES)

PROSPECT_DEFAULT = "view_only"

_PROSPECT_ALIASES = {
    "enhanced": "enhanced", "full": "enhanced",
    "view_only": "view_only", "view only": "view_only",
    "view-only": "view_only", "quick": "view_only",
    "scores": "view_only",
    "background": "background", "off": "background",
    "none": "background",
}


def normalize_prospect_level(value):
    """Map any stored/configured value to a prospect detail level."""
    v = str(value or "").strip().lower()
    return _PROSPECT_ALIASES.get(v, PROSPECT_DEFAULT)


def prospect_detail_for(code, sim_detail=None, overrides=None):
    """Effective detail level for one prospect league.

    sim_detail: gm.sim_detail dict (user setting, saved with career).
    overrides: league revolutionary_state['league_detail'] dict
    (headless/MP-host fallback). Default: view_only.
    """
    for source in (sim_detail, overrides):
        if isinstance(source, dict) and code in source:
            return normalize_prospect_level(source.get(code))
    return PROSPECT_DEFAULT


def prospect_picker_label(value):
    short = {"enhanced": "Enhanced — full daily sim (slowest)",
             "view_only": "View Only — weekly stats/table (fast)",
             "background": "Background — stats only (fastest)"}
    return short.get(normalize_prospect_level(value), str(value))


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
