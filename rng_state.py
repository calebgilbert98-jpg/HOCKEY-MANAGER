"""Career RNG plumbing: one seeded global stream, persisted in saves.

Beta7 audit open item: advance was nondeterministic across processes.
Root causes (qa_beta8_perf/REPORT.md): production never seeded the
global ``random`` module and never persisted its state, several
subsystems entropy-seeded private ``random.Random()`` instances, a few
seeded from ``hash()`` (process-randomized) or wall-clock time, and
schedule generation reseeded the global stream from ``time.time()``.

Contract after this module:
- A career has ``gm.rng_seed`` (int). ``apply_startup_settings`` seeds
  the global stream from settings['rng_seed'] if given, else from an
  entropy seed it generates and records (GUI path). Headless harnesses
  that pre-seed ``random`` keep ownership of the stream (no reseed)
  unless they pass a seed -- but saves still persist the stream.
- Every save carries ``rng_seed`` + ``rng_state`` (the global stream's
  exact position). Loading seeds load-time repair draws
  deterministically, then restores the saved position, so
  save -> load -> advance == advance without saving (replay parity),
  and two processes loading the same save advance identically.
- Old saves without rng fields derive a deterministic seed from the
  save's own content fingerprint: same file, same trajectory.
- Subsystems that need an isolated stream use ``stable_seed(...)``
  (hashlib, never ``hash()``) or ``preserve_global()`` around legacy
  code that seeds the global module for its own determinism.

Bounded exceptions (documented, cosmetic): uuid4 message/story ids,
wall-clock timestamps in save metadata, ``date.today()`` fallbacks in
UI-adjacent code. None branch the simulation trajectory.
"""
import contextlib
import hashlib
import random
import secrets

__all__ = [
    "stable_seed", "new_career_seed", "seed_global",
    "serialize_global_state", "restore_global_state",
    "derive_seed_from_save", "preserve_global", "scout_key",
]


def stable_seed(*parts) -> int:
    """Process-independent seed from string/int parts (never hash())."""
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode("utf-8", "replace"))
        h.update(b"\x1f")
    return int.from_bytes(h.digest()[:8], "big")


def new_career_seed() -> int:
    """Entropy seed for a brand-new career (recorded on the GM + save)."""
    return secrets.randbits(63)


def seed_global(seed) -> int:
    seed = int(seed)
    random.seed(seed)
    return seed


def serialize_global_state():
    """JSON/PDSS-safe snapshot of the global stream position."""
    version, internal, gauss_next = random.getstate()
    return {"version": int(version),
            "internal": [int(x) for x in internal],
            "gauss_next": gauss_next}


def restore_global_state(state) -> bool:
    """Restore a serialize_global_state() snapshot. False if malformed."""
    try:
        if not isinstance(state, dict):
            return False
        internal = tuple(int(x) for x in state["internal"])
        if len(internal) != 625:
            return False
        gauss_next = state.get("gauss_next")
        if gauss_next is not None:
            gauss_next = float(gauss_next)
        random.setstate((int(state.get("version", 3)), internal,
                         gauss_next))
        return True
    except Exception:
        return False


def derive_seed_from_save(save_data) -> int:
    """Deterministic seed for pre-rng_state saves, from save content.

    Uses fields every save carries; identical file -> identical seed in
    every process. (Two different saves that happen to share these
    fields still diverge once their different rosters consume draws.)
    """
    sd = save_data if isinstance(save_data, dict) else {}
    league = sd.get("league") or {}
    teams = league.get("teams") or []
    team_names = sorted(str(t.get("team_name", "")) for t in teams
                        if isinstance(t, dict))
    return stable_seed("puck-dynasty-legacy-save",
                       sd.get("game_date") or sd.get("current_date"),
                       sd.get("season_year"), sd.get("user_team"),
                       sd.get("integrity"), ",".join(team_names),
                       len(sd.get("game_results") or []))


@contextlib.contextmanager
def preserve_global():
    """Run legacy code that seeds/draws the global module for its own
    internal determinism without disturbing the career stream."""
    state = random.getstate()
    try:
        yield
    finally:
        random.setstate(state)


def scout_key(scout, team_name="") -> str:
    """Stable identity for seeded scout-belief noise.

    Staff.id is a uuid4: backfilled staff (old saves) and new hires get
    a fresh one per process, so seeding belief noise from it made
    perceived values -- and therefore signings/trades -- differ between
    processes advancing the same save (qa_beta8_perf). Name+role+club
    is the person identity that survives save/load.
    """
    name = str(getattr(scout, "full_name", "") or "").strip()
    if not name:
        first = str(getattr(scout, "first_name", "") or "").strip()
        last = str(getattr(scout, "last_name", "") or "").strip()
        name = (first + " " + last).strip()
    role = getattr(getattr(scout, "role", None), "name", None) \
        or str(getattr(scout, "role", "") or "")
    if name:
        return f"{name}|{role}|{team_name or ''}"
    return str(getattr(scout, "id", "") or "scout")
