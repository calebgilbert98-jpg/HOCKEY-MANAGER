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

Per-event/private-stream exceptions to the single global stream
(watched spatial game, draft-session AI picks, salary-cap growth,
draft-day trade-up calls) are seeded/persisted deterministically --
see event_seed/serialize_rng_state -- so none of them entropy-rerolls
on reload or shifts when the global stream is burned. The remaining
global-stream consumers (bulk games, trades, injuries) reproduce on
reload+same action but are burn-sensitive by design: any intervening
draw is a different trajectory, exactly as a different decision is.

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
    "serialize_rng_state", "restore_rng_state",
    "event_seed", "event_rng",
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


def serialize_rng_state(rng=None):
    """JSON/PDSS-safe snapshot of a Random stream position.

    ``rng=None`` snapshots the global career stream. Private streams
    (draft session, salary cap) persist through this same dict form so
    a reload resumes them exactly instead of entropy-reseeding.
    """
    version, internal, gauss_next = (rng or random).getstate()
    return {"version": int(version),
            "internal": [int(x) for x in internal],
            "gauss_next": gauss_next}


def serialize_global_state():
    """JSON/PDSS-safe snapshot of the global stream position."""
    return serialize_rng_state()


def restore_rng_state(rng, state) -> bool:
    """Restore a serialize_rng_state() snapshot into ``rng``.

    Also accepts the legacy raw ``getstate()`` tuple/list form older
    draft journals carry. False if malformed (caller falls back to a
    deterministic seed, never entropy). ``rng=None`` = global stream.
    """
    try:
        if isinstance(state, dict):
            internal = tuple(int(x) for x in state["internal"])
            version = int(state.get("version", 3))
            gauss_next = state.get("gauss_next")
        elif isinstance(state, (tuple, list)) and len(state) == 3:
            version = int(state[0])
            internal = tuple(int(x) for x in state[1])
            gauss_next = state[2]
        else:
            return False
        if len(internal) != 625:
            return False
        if gauss_next is not None:
            gauss_next = float(gauss_next)
        (rng or random).setstate((version, internal, gauss_next))
        return True
    except Exception:
        return False


def restore_global_state(state) -> bool:
    """Restore a serialize_global_state() snapshot. False if malformed."""
    return restore_rng_state(None, state)


def event_seed(career_seed, *parts) -> int:
    """Deterministic per-event seed: reload- and stream-burn-proof.

    Keyed by the career seed plus the event's stable identity (date,
    teams, pick number...), so reloading and repeating the same event
    reproduces it exactly, and burning global-stream draws on
    throwaway actions beforehand cannot reroll it. A genuinely
    different event (different identity parts) gets a different seed.
    Without a career seed (legacy/headless), draw from the global
    career stream instead: its position is persisted in saves, so
    reload+repeat still reproduces, though burning can shift it.
    """
    if career_seed is None:
        return random.getrandbits(63)
    return stable_seed("puck-dynasty-event", career_seed, *parts)


def event_rng(career_seed, *parts):
    """A private Random for one event; see event_seed."""
    return random.Random(event_seed(career_seed, *parts))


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
