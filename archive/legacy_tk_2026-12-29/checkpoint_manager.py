# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Crash-safe checkpoint system for Puck Dynasty.

The problem it solves: a crash mid fantasy-draft (or mid-season) used
to mean starting over. Checkpoints are lightweight, automatic,
rotating snapshots written at the moments that matter most:

    * game start                    -> "Game started"
    * after every Continue (day)    -> "Day <date>"
    * before the fantasy draft      -> "Before Fantasy Draft"
    * every fantasy draft round     -> "Fantasy Draft - Round <n>"
    * trade deadline day            -> "Trade Deadline"

Single-player and multiplayer-host games share the same ring. The
launcher attaches it for single-player via
:func:`attach_single_player_checkpoints` (and for a host via
``CheckpointManager(..., origin=ORIGIN_MULTIPLAYER_HOST)``);
multiplayer *clients* never checkpoint locally -- the host owns the
ring, and a client's own fallback file
(``saves/checkpoints/client_last_sync.hm``) is never touched here.
Day-advance checkpoints in single-player go through
:func:`single_player_day_checkpoint`, which is a no-op for host/client
(the host path already checkpoints on its snapshot worker).

Bounded by design (the "don't overload the save folder" requirement):

    * checkpoints live in ``saves/checkpoints/``, never in ``saves/``
      alongside the player's manual saves;
    * a fixed ring of ``slots`` files (default 5, hard-capped at
      ``MAX_SLOTS``) -- the oldest is overwritten, the folder can
      never grow past ``slots`` checkpoint files + one small
      ``manifest.json`` (plus the MP client's fallback file, which is
      not ours to prune);
    * writes are atomic (unique temp file + fsync + os.replace) so a
      crash *during* a checkpoint can't corrupt the previous one;
    * the player's manual ``saves/*.hm`` files are never touched;
    * a corrupt/missing manifest is rebuilt from the checkpoint files
      actually on disk instead of orphaning (and then pruning) them.

Crash detection: :func:`begin_session` is called once at launch. It
first records whether the *previous* session left its flag behind
(unclean exit), then writes this session's flag (pid + session id);
:func:`mark_clean_shutdown` removes it on tidy exit (also registered
with ``atexit`` by ``begin_session``). Recording the previous state
*before* overwriting the flag matters: the old flow wrote the flag at
launch and then tested for its existence, which was therefore always
true and offered recovery -- possibly from a stale multiplayer
checkpoint -- on every launch. :func:`recovery_offer` now only offers
a checkpoint written by the crashed session itself (entries carry the
session id and origin), so a checkpoint left over from an older
single-player/host game is not offered after, say, a multiplayer
client session crashes.

Threading: :meth:`CheckpointManager.checkpoint` reads live game objects
via ``create_save_data`` and performs no widget I/O, so it is safe to
call from the Continue handler and draft UI callbacks directly. It may
also run on the multiplayer snapshot worker thread: the host
guarantees (via ``snapshot_busy``) that no other thread mutates game
objects while a snapshot/checkpoint is in flight. An internal RLock
serializes checkpoint/manifest access so two concurrent checkpoint
calls (or a checkpoint racing clear/list) cannot interleave slot
selection, file replace, and manifest update.

Failure policy: checkpoints are best-effort (they must never crash the
game), but failures are never silent -- every failure path logs via
``logging`` (and checkpoint() failures also print), and checkpoint()
returns None. A malformed manifest (corrupt JSON, wrong types, entries
missing fields, path-traversal or non-checkpoint filenames) is
validated entry-by-entry: bad entries are dropped with a warning, good
ones survive, and wholly unreadable manifests are rebuilt from disk.

Multiplayer: the host owns checkpointing. Clients are told via
CHECKPOINT_NOTICE so their UI can toast "Host checkpointed".
Checkpoints are host-side state, so they use create_save_data()'s
default (mp_gm_token kept, for rejoin reservations after a host
restart) -- unlike client-bound STATE_SYNC snapshots, which must pass
strip_mp_tokens=True.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

CHECKPOINT_DIR = os.path.join("saves", "checkpoints")
MANIFEST_NAME = "manifest.json"
SESSION_FLAG = os.path.join("saves", "session.flag")
DEFAULT_SLOTS = 5
# Hard rotation bound: a slots value from settings/a caller typo must
# never turn the ring into an unbounded save folder.
MAX_SLOTS = 20

ORIGIN_SINGLE_PLAYER = "single_player"
ORIGIN_MULTIPLAYER_HOST = "multiplayer_host"
_KNOWN_ORIGINS = (ORIGIN_SINGLE_PLAYER, ORIGIN_MULTIPLAYER_HOST)

# Only ring files are ever listed/recovered/deleted. In particular a
# tampered manifest naming "manifest.json" or the MP client's
# "client_last_sync.hm" must not point recovery or clear() at them.
_CHECKPOINT_FILE_RE = re.compile(r"^checkpoint_(\d+)\.hm$")
_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime(_TIMESTAMP_FORMAT)


def _iso_from_mtime(mtime: float) -> str:
    return datetime.fromtimestamp(
        mtime, timezone.utc).strftime(_TIMESTAMP_FORMAT)


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.strptime(value, _TIMESTAMP_FORMAT)
    except ValueError:
        return False
    return True


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _validate_entry(entry: Any) -> Optional[Dict[str, Any]]:
    """Return a normalized manifest entry, or None if malformed.

    Required: a ring filename ``checkpoint_<n>.hm`` (plain basename, no
    directories -- a manifest must never point recovery/deletion
    outside the checkpoint dir, nor at the manifest/client fallback)
    and a parseable UTC ``timestamp`` (sort key; a garbage string like
    "zzzz" would otherwise sort newest forever). slot is derived from
    the filename, seq/bytes are coerced and clamped non-negative.
    """
    if not isinstance(entry, dict):
        logger.warning("Dropping malformed checkpoint entry %r", entry)
        return None
    filename = entry.get("filename")
    match = (_CHECKPOINT_FILE_RE.match(filename)
             if isinstance(filename, str) else None)
    if match is None:
        logger.warning(
            "Dropping checkpoint entry with bad filename %r", filename)
        return None
    timestamp = entry.get("timestamp")
    if not _valid_timestamp(timestamp):
        logger.warning(
            "Dropping checkpoint entry %r with bad timestamp %r",
            filename, timestamp)
        return None
    origin = entry.get("origin")
    session_id = entry.get("session_id")
    return {
        "slot": int(match.group(1)),
        "filename": filename,
        "label": str(entry.get("label") or "Checkpoint")[:200],
        "game_date": str(entry.get("game_date") or "")[:100],
        "timestamp": timestamp,
        "bytes": max(0, _safe_int(entry.get("bytes"), 0)),
        "seq": max(0, _safe_int(entry.get("seq"), 0)),
        "origin": origin if origin in _KNOWN_ORIGINS else "",
        "session_id": (session_id if isinstance(session_id, str)
                       and _SESSION_ID_RE.match(session_id) else ""),
        "rebuilt": bool(entry.get("rebuilt")),
    }


def _fsync_dir(directory: str) -> None:
    """Best-effort directory fsync so the rename itself is durable.

    POSIX only; on Windows opening a directory this way fails and the
    file fsync + os.replace already done is the available guarantee.
    """
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_bytes(path: str, blob: bytes) -> None:
    """Write ``blob`` to ``path`` atomically (unique tmp + fsync + replace).

    Raises OSError on failure after cleaning up the temp file; the
    previous file at ``path`` (if any) is left intact.
    """
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=directory, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.getsize(tmp) != len(blob):
            raise OSError(
                f"short write to {tmp}: "
                f"{os.path.getsize(tmp)} != {len(blob)} bytes")
        os.replace(tmp, path)
        _fsync_dir(directory)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


class CheckpointManager:
    """Rotating crash-recovery snapshots. UI-agnostic."""

    def __init__(self,
                 save_manager,
                 slots: int = DEFAULT_SLOTS,
                 checkpoint_dir: str = CHECKPOINT_DIR,
                 game_date_fn: Optional[Callable[[], str]] = None,
                 origin: str = ORIGIN_SINGLE_PLAYER,
                 session_id: Optional[str] = None):
        """
        :param save_manager: GameSaveManager -- uses ``create_save_data()``
            for snapshots and ``load_game(path)`` for recovery. May be
            None for listing-only use (recovery prompt).
        :param slots: ring size, clamped to ``[1, MAX_SLOTS]``; the
            folder never holds more than this many checkpoint files.
        :param game_date_fn: () -> display string for the manifest
            (e.g. ``lambda: str(gui.current_date)``).
        :param origin: ORIGIN_SINGLE_PLAYER or ORIGIN_MULTIPLAYER_HOST,
            recorded per entry so the recovery prompt can say what it
            is offering.
        :param session_id: defaults to the current session's id (see
            :func:`begin_session`) at checkpoint time.
        """
        self._save_manager = save_manager
        self._slots = min(MAX_SLOTS,
                          max(1, _safe_int(slots, DEFAULT_SLOTS)))
        self._dir = checkpoint_dir
        self._game_date_fn = game_date_fn
        self.origin = (origin if origin in _KNOWN_ORIGINS
                       else ORIGIN_SINGLE_PLAYER)
        self._session_id = session_id
        # RLock: latest() -> list_checkpoints() re-enters on one thread.
        self._lock = threading.RLock()
        os.makedirs(self._dir, exist_ok=True)
        # Async day checkpoints (Slice C): capture (create_save_data +
        # data-only encode to immutable bytes) happens on the CALLER's
        # thread --
        # that is the mutation-freeze point -- while gzip + atomic
        # write + manifest run on a worker that only ever touches
        # bytes/strings, never live game objects. Generation counter
        # keeps a slow older snapshot from overwriting a newer one;
        # a busy worker coalesces to the latest pending snapshot.
        self._async_lock = threading.Lock()
        self._async_pending = None   # (gen, label, game_date, raw, on_done)
        self._async_thread = None
        self._async_busy = False
        self._gen_counter = 0
        self._last_written_gen = 0
        self._async_atexit_registered = False
        self.last_async_error = None

    @property
    def slots(self) -> int:
        return self._slots

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------

    def checkpoint(self, label: str) -> Optional[str]:
        """Write a checkpoint snapshot. Returns the file path, or None.

        None always comes with a logged reason -- a checkpoint that
        silently never happens is worse than none, because crash
        recovery is then trusted but absent.
        """
        gen = self._next_gen()
        with self._lock:
            return self._checkpoint_locked(label, gen=gen)

    def _next_gen(self) -> int:
        with self._async_lock:
            self._gen_counter += 1
            return self._gen_counter

    @property
    def async_busy(self) -> bool:
        """True while an async checkpoint is queued or writing."""
        with self._async_lock:
            return self._async_busy or self._async_pending is not None

    def checkpoint_async(self, label: str,
                         on_done: Optional[Callable] = None) -> bool:
        """Queue a checkpoint; gzip/write/manifest run on a worker.

        Async-safe contract: ``create_save_data`` + encode run HERE,
        on the caller's thread, producing immutable bytes -- the
        caller must own game state at this moment (main thread, no
        concurrent mutation), exactly as for checkpoint(). After
        capture the worker touches only bytes, so the UI may mutate
        game objects freely while it writes. This removes the
        gzip + fsync + manifest cost (the seconds-scale tail on a
        full league) from the day-advance path; capture itself is
        still synchronous by design -- serializing live objects on
        a worker while the UI mutates them is how torn snapshots
        happen, and create_save_data returns some live-referenced
        lists, so even a deepcopy-free hand-off would be unsafe.

        Coalescing: if a snapshot is already queued (not yet
        writing), it is replaced by this newer one and its
        ``on_done`` fires with None (superseded). ``on_done(path)``
        otherwise fires ON THE WORKER THREAD -- marshal to the UI
        thread yourself. Returns True when queued, False when the
        capture failed (logged, never silent).
        """
        if self._save_manager is None:
            logger.error("Checkpoint %r failed: no save manager", label)
            print(f"Checkpoint failed ({label}): no save manager")
            return False
        gen = self._next_gen()
        try:
            from save_load_system import encode_save_bytes
            data = self._save_manager.create_save_data()
            raw = encode_save_bytes(data)
        except Exception:
            logger.exception("Checkpoint %r failed: capture", label)
            print(f"Checkpoint failed ({label}): could not serialize game")
            self.last_async_error = "capture failed"
            return False
        game_date = ""
        if self._game_date_fn is not None:
            try:
                game_date = str(self._game_date_fn())
            except Exception:
                logger.exception("Checkpoint game_date_fn failed")
        superseded = None
        with self._async_lock:
            if self._async_pending is not None:
                superseded = self._async_pending[4]
            self._async_pending = (gen, str(label), game_date, raw, on_done)
            start = self._async_thread is None or \
                not self._async_thread.is_alive()
            if start:
                self._async_thread = threading.Thread(
                    target=self._async_worker,
                    name="sp-checkpoint-worker", daemon=True)
            if not self._async_atexit_registered:
                self._async_atexit_registered = True
                atexit.register(self.flush_async, 10.0)
        if superseded is not None:
            try:
                superseded(None)
            except Exception:
                logger.exception("checkpoint on_done (superseded) failed")
        if start:
            self._async_thread.start()
        return True

    def _async_worker(self) -> None:
        while True:
            with self._async_lock:
                item, self._async_pending = self._async_pending, None
                if item is None:
                    self._async_busy = False
                    return
                self._async_busy = True
            gen, label, game_date, raw, on_done = item
            path = None
            try:
                # raw is already the encoded (compressed) envelope.
                with self._lock:
                    path = self._write_blob_locked(
                        raw, label, game_date, gen=gen)
                if path is None:
                    self.last_async_error = "write failed or superseded"
            except Exception:
                logger.exception("Async checkpoint %r failed", label)
                print(f"Checkpoint failed ({label}): async write failed")
                self.last_async_error = "async write failed"
            if on_done is not None:
                try:
                    on_done(path)
                except Exception:
                    logger.exception("checkpoint on_done failed")

    def _cancel_pending_async(self) -> None:
        """Invalidate queued/in-flight async captures.

        A snapshot captured before a clear()/recover must never land
        after it: clear would resurrect deleted checkpoints, and
        recovery would silently rewind 'latest' to pre-recovery
        state. Bumping the generation makes the worker drop it;
        the queued on_done fires with None (superseded)."""
        superseded = None
        with self._async_lock:
            if self._async_pending is not None:
                superseded = self._async_pending[4]
                self._async_pending = None
            self._gen_counter += 1
            self._last_written_gen = self._gen_counter
        if superseded is not None:
            try:
                superseded(None)
            except Exception:
                logger.exception("checkpoint on_done (cancelled) failed")

    def flush_async(self, timeout: Optional[float] = None) -> bool:
        """Wait for queued/writing async checkpoints. True when idle.

        Call before exit / save-load / recovery listing so the ring
        on disk is the ring the player just earned. Never raises.
        """
        import time as _time
        deadline = None if timeout is None else _time.monotonic() + timeout
        while True:
            with self._async_lock:
                busy = self._async_busy or self._async_pending is not None
                thread = self._async_thread
            if not busy:
                return True
            if deadline is not None and _time.monotonic() >= deadline:
                return False
            if thread is not None and thread.is_alive():
                thread.join(timeout=0.05)
            else:
                _time.sleep(0.01)

    def _checkpoint_locked(self, label: str,
                           gen: Optional[int] = None) -> Optional[str]:
        if self._save_manager is None:
            logger.error("Checkpoint %r failed: no save manager", label)
            print(f"Checkpoint failed ({label}): no save manager")
            return None
        try:
            # Host-side snapshot: default keeps mp_gm_token so GM
            # reservations survive recovery (see module docstring).
            data = self._save_manager.create_save_data()
        except Exception:
            logger.exception("Checkpoint %r failed: create_save_data", label)
            print(f"Checkpoint failed ({label}): could not serialize game")
            return None
        try:
            from save_load_system import encode_save_bytes
            blob = encode_save_bytes(data)
        except Exception:
            logger.exception("Checkpoint %r failed: encode", label)
            print(f"Checkpoint failed ({label}): could not encode snapshot")
            return None

        game_date = ""
        if self._game_date_fn is not None:
            try:
                game_date = str(self._game_date_fn())
            except Exception:
                logger.exception("Checkpoint game_date_fn failed")
                game_date = ""
        return self._write_blob_locked(blob, label, game_date, gen=gen)

    def checkpoint_bytes(self, blob: bytes, label: str,
                         game_date: str = "") -> Optional[str]:
        """Write a checkpoint from pre-serialized save bytes.

        The MP host's serialize-once path: net_host derives these bytes
        (tokens kept) from the same save-data dict as the STATE_SYNC
        broadcast, so the ring write must not re-run create_save_data.
        ``blob`` must decode safely (PDSS envelope, or legacy pickle
        under the restricted unpickler) -- arbitrary bytes are never
        written into the ring for a later load to execute. Same
        ring/manifest/failure policy as checkpoint().
        """
        if not blob:
            logger.error("Checkpoint %r failed: empty blob", label)
            print(f"Checkpoint failed ({label}): empty snapshot")
            return None
        try:
            from save_load_system import decode_save_bytes
            decode_save_bytes(bytes(blob))
        except Exception:
            logger.exception("Checkpoint %r rejected: blob does not "
                             "decode safely", label)
            print(f"Checkpoint failed ({label}): snapshot bytes "
                  "rejected (not a safe save format)")
            return None
        # Take a generation like every other capture: gen=None set
        # _last_written_gen to the counter, dropping an async
        # snapshot captured AFTER these bytes were serialized.
        gen = self._next_gen()
        with self._lock:
            return self._write_blob_locked(bytes(blob), label,
                                           str(game_date or ""),
                                           gen=gen)

    def _write_blob_locked(self, blob: bytes, label: str,
                           game_date: str,
                           gen: Optional[int] = None) -> Optional[str]:
        # Generation guard (async): a snapshot captured before the
        # newest written one must never land after it -- the ring's
        # "latest" would silently rewind. gen=None is authoritative
        # and always writes (legacy/internal callers only).
        if gen is not None and gen <= self._last_written_gen:
            logger.info(
                "Checkpoint %r superseded (gen %s <= written %s); dropped",
                label, gen, self._last_written_gen)
            return None
        manifest = self._read_manifest()
        entries = manifest.get("entries", [])
        slot = self._choose_slot(entries)
        filename = f"checkpoint_{slot:02d}.hm"
        path = os.path.join(self._dir, filename)

        entry = {
            "slot": slot,
            "filename": filename,
            "label": str(label)[:200],
            "game_date": game_date[:100],
            "timestamp": _utcnow_iso(),
            "bytes": len(blob),
            # Monotonic write order: timestamps alone can tie when
            # checkpoints are written within the same second. Never
            # reuse/regress a seq already in the manifest, even if the
            # manifest's own counter was tampered back to 0.
            "seq": max(_safe_int(manifest.get("seq"), 0),
                       max((e.get("seq", 0) for e in entries),
                            default=-1) + 1,
                       0),
            "origin": self.origin,
            "session_id": self._session_id or current_session_id() or "",
            "rebuilt": False,
        }
        try:
            _atomic_write_bytes(path, blob)
        except OSError:
            logger.exception("Checkpoint %r failed writing %s", label, path)
            print(f"Checkpoint failed ({label}): could not write {path}")
            return None

        entries = [e for e in entries if e.get("slot") != slot]
        entries.append(entry)
        # Enforce the ring even if slots was shrunk between runs.
        entries = sorted(entries,
                         key=lambda e: (e["timestamp"], e.get("seq", 0))
                         )[-self._slots:]
        self._prune_stale_files({e["filename"] for e in entries})
        manifest["entries"] = entries
        manifest["next_slot"] = (slot + 1) % self._slots
        manifest["seq"] = entry["seq"] + 1
        if not self._write_manifest(manifest):
            # The snapshot file exists but the manifest does not list
            # it; report failure instead of a path recovery can't find
            # through the manifest. (The orphan is merged back into
            # the listing by _read_manifest while it is the newest
            # file, and pruned once a newer checkpoint lands.)
            print(f"Checkpoint failed ({label}): manifest write failed")
            return None
        # Any successful write invalidates older in-flight captures.
        self._last_written_gen = max(
            self._last_written_gen,
            gen if gen is not None else self._gen_counter)
        return path

    def _choose_slot(self, entries: List[Dict[str, Any]]) -> int:
        """Next ring slot, derived from the entries themselves.

        Fill unused slots first; once the ring is full overwrite the
        oldest entry. Deriving this (instead of trusting the
        manifest's next_slot counter) makes rotation self-healing
        after a corrupt/tampered manifest.
        """
        used = {e["slot"] for e in entries if e["slot"] < self._slots}
        for slot in range(self._slots):
            if slot not in used:
                return slot
        oldest = min(entries,
                     key=lambda e: (e["timestamp"], e.get("seq", 0)))
        return oldest["slot"] % self._slots

    # ------------------------------------------------------------------
    # Reading / recovery
    # ------------------------------------------------------------------

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        """Newest-first list of checkpoint entries (validated, bounded)."""
        with self._lock:
            manifest = self._read_manifest()
            entries = [e for e in manifest.get("entries", [])
                       if os.path.exists(os.path.join(self._dir,
                                                      e["filename"]))]
            entries.sort(
                key=lambda e: (e["timestamp"], e.get("seq", 0)),
                reverse=True)
            return entries[:self._slots]

    def latest(self) -> Optional[Dict[str, Any]]:
        entries = self.list_checkpoints()
        return entries[0] if entries else None

    def recover_entry(self, entry: Optional[Dict[str, Any]],
                      quiet: bool = False) -> Optional[Dict[str, Any]]:
        """Load one checkpoint entry into the game. Returns it or None.

        The entry is re-validated here, so a caller handing back a
        stale/tampered dict cannot point load_game outside the ring.
        """
        # Recovery is a state boundary: a queued pre-recovery async
        # snapshot must not land afterwards and rewind the ring.
        self._cancel_pending_async()
        valid = _validate_entry(entry) if entry is not None else None
        if valid is None:
            logger.warning("recover_entry: invalid entry %r", entry)
            return None
        if self._save_manager is None:
            logger.error("recover_entry: no save manager")
            return None
        path = os.path.join(self._dir, valid["filename"])
        try:
            try:
                ok = self._save_manager.load_game(path, quiet=quiet)
            except TypeError:
                # A save manager without the quiet kwarg (older code /
                # test doubles).
                ok = self._save_manager.load_game(path)
        except Exception:
            logger.exception("recover_entry: load_game(%s) raised", path)
            return None
        if not ok:
            logger.error("recover_entry: load_game(%s) returned False",
                         path)
            return None
        return valid

    def recover_latest(self) -> Optional[Dict[str, Any]]:
        """Load the newest checkpoint into the game. Returns its entry.

        Falls back to older checkpoints if the newest fails to load
        (e.g. truncated by a crash the atomic write could not cover,
        such as a failing disk): one bad snapshot must not hide every
        good one behind it.
        """
        entries = self.list_checkpoints()
        if not entries:
            logger.warning("recover_latest: no checkpoints available")
            return None
        for entry in entries:
            recovered = self.recover_entry(entry)
            if recovered is not None:
                return recovered
        logger.error("recover_latest: every checkpoint failed to load")
        return None

    def clear(self) -> None:
        """Delete every ring checkpoint and reset the manifest.

        Only ``checkpoint_<n>.hm`` files are removed; the manifest is
        rewritten empty and the MP client's ``client_last_sync.hm``
        fallback in the same folder is left alone.
        """
        self._cancel_pending_async()
        with self._lock:
            try:
                names = os.listdir(self._dir)
            except OSError:
                logger.exception("clear: could not list %s", self._dir)
                names = []
            for name in names:
                if not _CHECKPOINT_FILE_RE.match(name):
                    continue
                try:
                    os.remove(os.path.join(self._dir, name))
                except FileNotFoundError:
                    pass
                except OSError:
                    logger.exception(
                        "clear: could not remove checkpoint %s", name)
            if not self._write_manifest({"entries": [], "next_slot": 0,
                                         "seq": 0}):
                logger.error("clear: manifest reset failed")

    # ------------------------------------------------------------------
    # Manifest helpers (atomic JSON)
    # ------------------------------------------------------------------

    def _manifest_path(self) -> str:
        return os.path.join(self._dir, MANIFEST_NAME)

    def _read_manifest(self) -> Dict[str, Any]:
        """Read + validate the manifest; never raises, never crashes list.

        Missing/corrupt manifest (or a non-dict / non-list-entries
        one) is rebuilt from the checkpoint files on disk, so the
        snapshots a crash left behind stay recoverable instead of
        being pruned as orphans by the next checkpoint. Malformed
        entries in an otherwise readable manifest are dropped
        individually, duplicates by filename collapse to the newest,
        and a ring file newer than every listed entry (its manifest
        write failed) is merged back in.
        """
        try:
            manifest_mtime = os.path.getmtime(self._manifest_path())
            with open(self._manifest_path(), "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            return self._rebuild_manifest("missing")
        except (OSError, ValueError) as e:
            logger.warning(
                "Checkpoint manifest %s unreadable/corrupt (%s); "
                "rebuilding from checkpoint files on disk",
                self._manifest_path(), e)
            return self._rebuild_manifest("corrupt")
        if not isinstance(data, dict) \
                or not isinstance(data.get("entries", []), list):
            logger.warning(
                "Checkpoint manifest %s has the wrong shape; rebuilding "
                "from checkpoint files on disk", self._manifest_path())
            return self._rebuild_manifest("wrong shape")

        by_filename: Dict[str, Dict[str, Any]] = {}
        for raw in data.get("entries", []):
            entry = _validate_entry(raw)
            if entry is None:
                continue
            previous = by_filename.get(entry["filename"])
            if previous is None or (
                    (entry["timestamp"], entry["seq"])
                    >= (previous["timestamp"], previous["seq"])):
                by_filename[entry["filename"]] = entry
        entries = list(by_filename.values())
        entries.extend(self._orphan_entries(entries, manifest_mtime))
        return {
            "entries": entries,
            "next_slot": _safe_int(data.get("next_slot"), 0),
            "seq": max(_safe_int(data.get("seq"), 0),
                       max((e["seq"] for e in entries), default=-1) + 1),
        }

    def _disk_entries(self) -> List[Dict[str, Any]]:
        """Entries synthesized from ring files on disk (mtime-ordered)."""
        found = []
        try:
            names = os.listdir(self._dir)
        except OSError:
            logger.exception("Could not list checkpoint dir %s", self._dir)
            return found
        for name in names:
            match = _CHECKPOINT_FILE_RE.match(name)
            if match is None:
                continue
            path = os.path.join(self._dir, name)
            try:
                stat = os.stat(path)
            except OSError:
                logger.exception("Could not stat checkpoint %s", path)
                continue
            if stat.st_size <= 0:
                logger.warning("Ignoring empty checkpoint file %s", path)
                continue
            found.append((stat.st_mtime, name, {
                "slot": int(match.group(1)),
                "filename": name,
                "label": "Recovered checkpoint",
                "game_date": "",
                "timestamp": _iso_from_mtime(stat.st_mtime),
                "bytes": stat.st_size,
                "seq": 0,  # assigned below, in mtime order
                "origin": "",
                "session_id": "",
                "rebuilt": True,
            }))
        found.sort(key=lambda item: (item[0], item[1]))
        entries = []
        for seq, (_mtime, _name, entry) in enumerate(found):
            entry["seq"] = seq
            entries.append(entry)
        return entries

    def _rebuild_manifest(self, reason: str) -> Dict[str, Any]:
        entries = self._disk_entries()
        if entries:
            logger.warning(
                "Rebuilt checkpoint manifest (%s) with %d entr%s from "
                "disk", reason, len(entries),
                "y" if len(entries) == 1 else "ies")
        newest = entries[-1] if entries else None
        return {
            "entries": entries,
            "next_slot": ((newest["slot"] + 1) % self._slots
                          if newest else 0),
            "seq": len(entries),
        }

    def _orphan_entries(
            self, listed: List[Dict[str, Any]],
            manifest_mtime: float) -> List[Dict[str, Any]]:
        """Ring files written after the manifest (its update was lost).

        Compared by file mtime against the manifest's own mtime, not
        by the second-resolution entry timestamps: a snapshot whose
        manifest write failed post-dates the manifest on disk, while
        prune-pending leftovers pre-date it and stay unlisted.
        """
        if not listed:
            # A valid empty manifest is authoritative (e.g. after
            # clear() with a failed file deletion): do not resurrect.
            return []
        listed_names = {e["filename"] for e in listed}
        next_seq = max(e["seq"] for e in listed) + 1
        orphans = []
        for entry in self._disk_entries():
            if entry["filename"] in listed_names:
                continue
            try:
                mtime = os.path.getmtime(
                    os.path.join(self._dir, entry["filename"]))
            except OSError:
                continue
            if mtime > manifest_mtime + 0.001:
                entry["seq"] = next_seq
                next_seq += 1
                orphans.append(entry)
        if orphans:
            logger.warning(
                "Merged %d orphan checkpoint(s) written after the "
                "manifest back into the listing", len(orphans))
        return orphans

    def _write_manifest(self, manifest: Dict[str, Any]) -> bool:
        """Atomically write the manifest. Returns success (logs failure)."""
        try:
            blob = json.dumps(manifest, indent=1).encode("utf-8")
            _atomic_write_bytes(self._manifest_path(), blob)
            return True
        except (OSError, TypeError, ValueError):
            logger.exception(
                "Failed to write checkpoint manifest %s",
                self._manifest_path())
            return False

    def _prune_stale_files(self, live: set) -> List[str]:
        removed = []
        try:
            names = os.listdir(self._dir)
        except OSError:
            logger.exception("Could not list checkpoint dir %s", self._dir)
            return removed
        for name in names:
            if _CHECKPOINT_FILE_RE.match(name) and name not in live:
                try:
                    os.remove(os.path.join(self._dir, name))
                    removed.append(name)
                except OSError:
                    logger.exception(
                        "Could not prune stale checkpoint %s", name)
        return removed


# ----------------------------------------------------------------------
# Session flag: did the last run exit cleanly?
# ----------------------------------------------------------------------
#
# _session_state[abspath(flag)] = {
#     "session_id": this process's id for that flag,
#     "started_at": this session's start (ISO UTC),
#     "crashed_previous": bool recorded BEFORE overwriting the flag,
#     "crashed_session_id": id from the leftover flag ("" if legacy),
#     "crashed_started_at": start time from the leftover flag ("" ),
# }
_session_state: Dict[str, Dict[str, Any]] = {}
_session_state_lock = threading.Lock()
_atexit_registered: set = set()


def _read_session_flag(flag_path: str) -> Optional[Dict[str, Any]]:
    """Parsed leftover flag, {} if present-but-unreadable, None if absent."""
    try:
        with open(flag_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        # A flag we cannot parse still means "did not shut down
        # cleanly" (clean shutdown deletes it); treat as legacy.
        return {}
    return data if isinstance(data, dict) else {}


def begin_session(flag_path: str = SESSION_FLAG) -> bool:
    """Arm crash detection for this launch. Returns crashed_previous.

    Call once at startup, before offering recovery. The previous
    session's state is captured before this session's flag overwrites
    it, and repeat calls in the same process (launcher.py, then the
    enhanced launcher) return the captured value instead of mistaking
    our own flag for a crash. Clean shutdown is registered with
    atexit; explicit mark_clean_shutdown() calls remain correct.
    """
    key = os.path.abspath(flag_path)
    with _session_state_lock:
        state = _session_state.get(key)
        if state is not None:
            return bool(state["crashed_previous"])

        leftover = _read_session_flag(flag_path)
        crashed_previous = leftover is not None
        crashed_session_id = ""
        crashed_started_at = ""
        if leftover:
            sid = leftover.get("session_id")
            if isinstance(sid, str) and _SESSION_ID_RE.match(sid):
                crashed_session_id = sid
            started = leftover.get("started_at")
            if _valid_timestamp(started):
                crashed_started_at = started

        state = {
            "session_id": uuid.uuid4().hex,
            "started_at": _utcnow_iso(),
            "crashed_previous": crashed_previous,
            "crashed_session_id": crashed_session_id,
            "crashed_started_at": crashed_started_at,
        }
        _session_state[key] = state
        if key not in _atexit_registered:
            _atexit_registered.add(key)
            atexit.register(mark_clean_shutdown, flag_path)

    try:
        _atomic_write_bytes(flag_path, json.dumps({
            "pid": os.getpid(),
            "session_id": state["session_id"],
            "started_at": state["started_at"],
            "note": "removed on clean shutdown",
        }).encode("utf-8"))
    except OSError:
        # Crash detection is best-effort; a read-only saves/ must not
        # stop the game launching. The captured crashed_previous is
        # still valid for the recovery prompt.
        logger.exception("Could not write session flag %s", flag_path)
    return crashed_previous


def mark_session_start(flag_path: str = SESSION_FLAG) -> bool:
    """Backward-compatible alias for :func:`begin_session`."""
    return begin_session(flag_path)


def mark_clean_shutdown(flag_path: str = SESSION_FLAG) -> None:
    """Call on tidy exit (launcher close / game exit / atexit).

    Only removes the flag if it is still this session's (or no session
    was begun in this process, e.g. the emergency-exit path): one
    instance exiting cleanly must not erase another still-running
    instance's crash evidence.
    """
    try:
        key = os.path.abspath(flag_path)
    except OSError:
        # atexit after the cwd was deleted (tests): nothing to clean.
        return
    with _session_state_lock:
        state = _session_state.pop(key, None)
    if state is not None:
        current = _read_session_flag(flag_path)
        if current is None:
            return
        sid = current.get("session_id")
        if isinstance(sid, str) and sid \
                and sid != state["session_id"]:
            logger.warning(
                "Session flag %s belongs to another session; "
                "leaving it in place", flag_path)
            return
    try:
        os.remove(flag_path)
    except FileNotFoundError:
        pass
    except OSError:
        logger.exception("Could not remove session flag %s", flag_path)


def previous_session_crashed(flag_path: str = SESSION_FLAG) -> bool:
    """True if a session flag is present at ``flag_path``.

    Low-level/legacy semantics kept for existing callers: after
    begin_session() this is *this* session's flag, so it does not by
    itself mean the previous session crashed. Use
    :func:`crashed_previous_session` / :func:`recovery_offer` for the
    recovery decision.
    """
    return os.path.exists(flag_path)


def _crashed_info(flag_path: str) -> Dict[str, Any]:
    """{crashed, session_id, started_at} for the previous session."""
    key = os.path.abspath(flag_path)
    with _session_state_lock:
        state = _session_state.get(key)
    if state is not None:
        return {
            "crashed": bool(state["crashed_previous"]),
            "session_id": state["crashed_session_id"],
            "started_at": state["crashed_started_at"],
        }
    # begin_session() not called (yet): peek without overwriting, so
    # the prompt decision is still correct if a launcher checks first.
    leftover = _read_session_flag(flag_path)
    if leftover is None:
        return {"crashed": False, "session_id": "", "started_at": ""}
    sid = leftover.get("session_id")
    started = leftover.get("started_at")
    return {
        "crashed": True,
        "session_id": (sid if isinstance(sid, str)
                       and _SESSION_ID_RE.match(sid) else ""),
        "started_at": started if _valid_timestamp(started) else "",
    }


def crashed_previous_session(flag_path: str = SESSION_FLAG) -> bool:
    """True if the session before this launch died uncleanly."""
    return bool(_crashed_info(flag_path)["crashed"])


def current_session_id(flag_path: str = SESSION_FLAG) -> Optional[str]:
    """This process's session id, or None if begin_session not called.

    Checkpoint writes tag entries with this id; they do not know which
    flag path the launcher used, so when exactly one session is active
    in this process its id is the answer regardless of flag path.
    """
    key = os.path.abspath(flag_path)
    with _session_state_lock:
        state = _session_state.get(key)
        if state is None and len(_session_state) == 1:
            state = next(iter(_session_state.values()))
    return state["session_id"] if state is not None else None


def _reset_session_tracking(flag_path: Optional[str] = None) -> None:
    """Forget in-process session state (tests / simulated relaunch).

    Does not touch the flag file: that is what makes the next
    begin_session() see exactly what a crashed process left behind.
    """
    with _session_state_lock:
        if flag_path is None:
            _session_state.clear()
        else:
            _session_state.pop(os.path.abspath(flag_path), None)


# ----------------------------------------------------------------------
# Recovery decision + single-player wiring
# ----------------------------------------------------------------------

def recoverable_entries(
        flag_path: str = SESSION_FLAG,
        checkpoint_dir: str = CHECKPOINT_DIR,
        slots: int = DEFAULT_SLOTS) -> List[Dict[str, Any]]:
    """Newest-first checkpoints the recovery prompt may offer.

    Empty unless the previous session crashed. When the crashed
    session's id is known, only its own checkpoints qualify (a stale
    checkpoint from an older game -- e.g. a multiplayer host ring
    left behind before a client session -- is not offered). Untagged
    entries (legacy checkpoints, or a manifest rebuilt from disk)
    qualify only if they were written at/after the crashed session
    started; with a legacy flag carrying neither id nor start time,
    the newest checkpoint is offered as before.
    """
    info = _crashed_info(flag_path)
    if not info["crashed"]:
        return []
    entries = CheckpointManager(
        None, slots=slots, checkpoint_dir=checkpoint_dir
    ).list_checkpoints()
    offered = []
    for entry in entries:
        session_id = entry.get("session_id") or ""
        if info["session_id"] and session_id:
            if session_id == info["session_id"]:
                offered.append(entry)
        elif info["started_at"]:
            if entry["timestamp"] >= info["started_at"]:
                offered.append(entry)
        else:
            offered.append(entry)
    return offered


def recovery_offer(
        flag_path: str = SESSION_FLAG,
        checkpoint_dir: str = CHECKPOINT_DIR,
        slots: int = DEFAULT_SLOTS) -> Optional[Dict[str, Any]]:
    """The checkpoint to offer recovering, or None (see above)."""
    entries = recoverable_entries(flag_path, checkpoint_dir, slots)
    return entries[0] if entries else None


def _is_mp_client(app: Any) -> bool:
    return (getattr(app, "mp_client", None) is not None
            and getattr(app, "mp_host", None) is None)


def attach_single_player_checkpoints(
        app: Any,
        game_manager: Any = None,
        *,
        label: str = "Game started",
        checkpoint_now: bool = True,
        slots: int = DEFAULT_SLOTS,
        checkpoint_dir: str = CHECKPOINT_DIR
        ) -> Optional[CheckpointManager]:
    """Attach the checkpoint ring to a single-player game. Idempotent.

    Sets ``app.checkpoint_manager`` and ``game_manager.checkpoint_manager``
    (the fantasy-draft hooks read the latter) to one shared manager and,
    unless an identical checkpoint was just taken this session, writes
    the ``label`` checkpoint immediately -- so even a crash before the
    first day advance has a current-session snapshot to recover.

    Multiplayer clients are refused (the host owns the ring; a client
    must not overwrite it). If a host is already attached the existing
    manager is kept and its origin is not downgraded. Returns the
    manager, or None (logged) if there is nothing to attach to.
    Never raises: checkpointing must not stop a game starting.
    """
    if app is None:
        logger.error("attach_single_player_checkpoints: no app")
        return None
    if _is_mp_client(app):
        logger.info(
            "attach_single_player_checkpoints: multiplayer client; "
            "the host owns checkpointing, not attaching locally")
        return None
    gm = game_manager if game_manager is not None \
        else getattr(app, "game_manager", None)
    save_manager = getattr(app, "save_manager", None)
    if save_manager is None and gm is not None:
        save_manager = getattr(gm, "save_manager", None)
    if save_manager is None:
        logger.error(
            "attach_single_player_checkpoints: no save_manager on "
            "app/game_manager; checkpoints unavailable")
        print("Checkpoints unavailable: no save manager")
        return None

    is_host = getattr(app, "mp_host", None) is not None
    existing = getattr(app, "checkpoint_manager", None)
    if not isinstance(existing, CheckpointManager) and gm is not None:
        existing = getattr(gm, "checkpoint_manager", None)
    try:
        if isinstance(existing, CheckpointManager) \
                and existing._save_manager is save_manager \
                and os.path.abspath(existing._dir) \
                == os.path.abspath(checkpoint_dir):
            cpm = existing
            if not is_host:
                # Host wiring failed and fell back to single-player,
                # or a plain re-attach: future entries are SP now.
                cpm.origin = ORIGIN_SINGLE_PLAYER
        else:
            def _game_date() -> str:
                date = getattr(app, "current_date", None)
                if date is None and gm is not None:
                    date = getattr(gm, "current_date", None)
                return str(date) if date is not None else ""

            cpm = CheckpointManager(
                save_manager, slots=slots,
                checkpoint_dir=checkpoint_dir,
                game_date_fn=_game_date,
                origin=(ORIGIN_MULTIPLAYER_HOST if is_host
                        else ORIGIN_SINGLE_PLAYER))
    except Exception:
        logger.exception(
            "attach_single_player_checkpoints: could not create "
            "CheckpointManager")
        print("Checkpoints unavailable: could not create checkpoint "
              "manager")
        return None

    try:
        app.checkpoint_manager = cpm
    except Exception:
        logger.exception("Could not set app.checkpoint_manager")
    if gm is not None:
        try:
            gm.checkpoint_manager = cpm
        except Exception:
            logger.exception("Could not set game_manager.checkpoint_manager")

    if checkpoint_now:
        latest = cpm.latest()
        already = (
            latest is not None
            and latest.get("label") == label
            and latest.get("session_id")
            and latest.get("session_id") == current_session_id())
        if not already:
            cpm.checkpoint(label)
    return cpm


def single_player_day_checkpoint(
        app: Any,
        label: Optional[str] = None) -> Optional[str]:
    """Checkpoint after a successful single-player day advance.

    The main.py hook (end of simulate_day's success path, where the
    host branch checkpoints on its snapshot worker) is::

        host = getattr(self, 'mp_host', None)
        if host is not None:
            ... existing host checkpoint/broadcast ...
        else:
            from checkpoint_manager import single_player_day_checkpoint
            single_player_day_checkpoint(self)

    No-op (None) for a multiplayer host (its worker already
    checkpoints -- a second synchronous one would double-write the
    ring) and for a client (host owns the ring). Lazily attaches the
    ring if the launch path never did, so direct-launch games are
    covered too. Synchronous like the fantasy-draft checkpoints:
    create_save_data over the full league is seconds-scale, which is
    the price of not serializing live objects from a worker thread
    while the UI can mutate them. Never raises.
    """
    if app is None or _is_mp_client(app) \
            or getattr(app, "mp_host", None) is not None:
        return None
    try:
        cpm = getattr(app, "checkpoint_manager", None)
        if not isinstance(cpm, CheckpointManager):
            cpm = attach_single_player_checkpoints(
                app, checkpoint_now=False)
        if cpm is None:
            return None
        if label is None:
            date = getattr(app, "current_date", "")
            label = f"Day {date}".strip()
        return cpm.checkpoint(label)
    except Exception:
        logger.exception("single_player_day_checkpoint failed")
        return None


def single_player_day_checkpoint_async(
        app: Any,
        label: Optional[str] = None,
        on_done: Optional[Callable] = None) -> bool:
    """Async variant of single_player_day_checkpoint (Slice C).

    Same SP-only semantics (no-op False for MP host/client, lazy
    attach), but gzip/write/manifest run on the checkpoint worker
    so auto-advance no longer pays the full serialize-to-disk tail
    on the main thread every day. Capture still happens here, on
    the caller's thread (see CheckpointManager.checkpoint_async
    for the mutation-freeze contract). Never raises.
    """
    if app is None or _is_mp_client(app) \
            or getattr(app, "mp_host", None) is not None:
        return False
    try:
        cpm = getattr(app, "checkpoint_manager", None)
        if not isinstance(cpm, CheckpointManager):
            cpm = attach_single_player_checkpoints(
                app, checkpoint_now=False)
        if cpm is None:
            return False
        if label is None:
            date = getattr(app, "current_date", "")
            label = f"Day {date}".strip()
        return cpm.checkpoint_async(label, on_done=on_done)
    except Exception:
        logger.exception("single_player_day_checkpoint_async failed")
        return False


def checkpoint_summary(entry: Optional[Dict[str, Any]]) -> str:
    """One-line human description for dialogs and toasts."""
    if entry is None:
        return "no checkpoints available"
    if not isinstance(entry, dict):
        return "checkpoint unavailable"
    when = entry.get("game_date") or entry.get("timestamp", "?")
    origin = entry.get("origin")
    suffix = ""
    if origin == ORIGIN_SINGLE_PLAYER:
        suffix = ", single-player"
    elif origin == ORIGIN_MULTIPLAYER_HOST:
        suffix = ", multiplayer host (recovers as single-player)"
    return f"{entry.get('label', 'Checkpoint')} ({when}{suffix})"
