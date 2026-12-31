# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""
Comprehensive Save/Load System for Hockey Manager
Handles saving and loading complete game states including players, teams, leagues, and progress
"""

import copy as _copy
import itertools
import logging
import os
import sys
import tempfile
from datetime import datetime, date, timedelta
from enum import Enum
from typing import Dict, Any, Optional, List
import hashlib
import threading
from dataclasses import asdict

logger = logging.getLogger(__name__)


def _plain_copy(obj):
    """Deep copy of plain save data (dict/list/scalars); {} for
    anything else. Used for club_finances so a save snapshot never
    aliases live ledger dicts."""
    if isinstance(obj, dict):
        return {k: _plain_copy(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain_copy(v) for v in obj]
    if obj is None or type(obj) in (str, int, float, bool):
        return obj
    return {}

# Tk/CTk are ONLY for the legacy SaveLoadView at the bottom of this
# module. The save/load core (GameSaveManager, used by the native Qt
# app and headless tools) must import and work when tkinter /
# customtkinter are absent -- previously a missing customtkinter
# killed this whole module at import, GameManager swallowed it, and
# save_manager silently became None (no save system at all).
_SAVE_UI_IMPORT_ERROR = None
try:
    import tkinter as tk
except Exception as _e:  # pragma: no cover - depends on install
    tk = None
    _SAVE_UI_IMPORT_ERROR = f"tkinter unavailable: {_e}"
# ttk/filedialog are only used by the legacy Tk SaveLoadView;
# importing them at module import taxed every native/headless
# startup (~60ms importtime) for a screen it never opens.
ttk = filedialog = None


def _ensure_legacy_ui_imports():
    global ttk, filedialog
    if ttk is None or filedialog is None:
        from tkinter import ttk as _ttk, filedialog as _fd
        ttk, filedialog = _ttk, _fd
try:
    from popup_system import messagebox, InGamePopup, simpledialog
except Exception as _e:
    _SAVE_UI_IMPORT_ERROR = _SAVE_UI_IMPORT_ERROR or f"popup_system unavailable: {_e}"

    class _HeadlessMessagebox:
        """Visible fallback: errors print/log instead of vanishing."""
        @staticmethod
        def _show(kind, title, text):
            msg = f"{title}: {text}"
            print(msg)
            (logger.error if kind == "error" else logger.warning)(msg)
        @classmethod
        def showerror(cls, title, text, **kw):
            cls._show("error", title, text)
        @classmethod
        def showwarning(cls, title, text, **kw):
            cls._show("warning", title, text)
        @classmethod
        def showinfo(cls, title, text, **kw):
            print(f"{title}: {text}")
        @staticmethod
        def askyesno(title, text, **kw):
            print(f"{title}: {text} (headless: answering No)")
            return False

    messagebox = _HeadlessMessagebox
    InGamePopup = object
    simpledialog = None
try:
    import customtkinter as ctk
    _CTK_AVAILABLE = True
except Exception as _e:
    _CTK_AVAILABLE = False
    _SAVE_UI_IMPORT_ERROR = _SAVE_UI_IMPORT_ERROR or f"customtkinter unavailable: {_e}"

    class _CtkStub:
        CTkFrame = object
        def __getattr__(self, name):
            raise RuntimeError(
                "legacy Tk save view unavailable: "
                + str(_SAVE_UI_IMPORT_ERROR)
                + ". The native save screen does not need it.")
    ctk = _CtkStub()
# Pinned constant (fix2 lane B): was imported from ctk_theme
# (BG="#0e0e11" there), which dragged the Tk theme module into the
# native bundle closure for one color used by the legacy Tk view.
BG = "#0e0e11"

#: True when the legacy Tk/CTk save view can actually be constructed.
SAVE_UI_AVAILABLE = bool(_CTK_AVAILABLE and tk is not None)


class SaveSerializationError(RuntimeError):
    """Save data could not be serialized completely.

    Raised instead of silently writing a save with a pool/team/player
    missing: a loud failed save beats a quietly truncated career.
    """


# -- Gating T2-Phase 3: rename-file prompt resolver (module level so a
# post-load answer always finds it) ------------------------------------
def _rename_file_answer(session_id, dialog_id, value, **kwargs):
    """DIALOG_RESOLVERS['rename_file_answer']: apply the rename named in
    resolver_args; empty/dismissed value or missing file is a no-op."""
    try:
        _fp = kwargs.get("filepath", "")
        if not value or not str(value).strip() or not _fp:
            return False
        _nn = str(value).strip()
        if not _nn.endswith('.hm'):
            _nn += '.hm'
        _np = os.path.join(os.path.dirname(_fp), _nn)
        os.rename(_fp, _np)
        return True
    except Exception:
        return False


try:
    from popup_system import register_dialog_resolver as _sl_reg
    _sl_reg("rename_file_answer", _rename_file_answer)
except Exception:
    pass


def _safe_asdict(obj: Any) -> Dict[str, Any]:
    """asdict() for a dataclass, else its __dict__, else {}. Never raises."""
    try:
        if obj is None:
            return {}
        try:
            return asdict(obj)
        except Exception:
            d = getattr(obj, "__dict__", None)
            return dict(d) if isinstance(d, dict) else {}
    except Exception:
        return {}


def _safe_int(value, default=0):
    """int(value) that never raises (bool/garbage/None -> default)."""
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clamp_num(value, lo, hi, default=None):
    """Finite-number clamp for restored save values. Edited/corrupt
    saves must not inject 9999 attributes, negative money or NaN into
    the sim; garbage -> default (or lo when no default given)."""
    if isinstance(value, bool):
        return default if default is not None else lo
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default if default is not None else lo
    if v != v or v in (float("inf"), float("-inf")):
        return default if default is not None else lo
    v = max(lo, min(hi, v))
    return int(v) if float(v).is_integer() and isinstance(lo, int) else v


def encode_save_bytes(data) -> bytes:
    """Encode save data as a data-only PDSS envelope (no pickle).

    A .hm file is routinely shared (MP fallback promotion, bug-report
    saves, downloads), so loading one must never execute code embedded
    in it. PDSS (multiplayer.snapshot) is the same signed-envelope
    codec STATE_SYNC uses; local saves are unsigned (integrity comes
    from validate_save_data's fingerprint) but still data-only.
    Never falls back to pickle. _plain_data_graph first converts
    non-encodable leaves (staged callables -> None, disallowed enums
    -> name, live refs -> ref dicts) so real career graphs encode;
    anything still unencodable raises SaveSerializationError.
    """
    from multiplayer import snapshot as _snap
    try:
        # Local saves compress at level 6 (MP STATE_SYNC keeps the
        # level-1 speed tradeoff): measured -37% bytes for ~+1.4s on
        # a season-3 save, paid on the checkpoint/save path only.
        # Signing/envelope format unchanged; decoder is level-agnostic.
        return _snap.encode_snapshot(_plain_data_graph(data),
                                     zlib_level=6)
    except Exception as e:
        raise SaveSerializationError(
            f"save data is not data-only encodable: {e}") from e


def _plain_data_graph(data):
    """Copy of the save graph with every non-PDSS-encodable leaf
    converted to plain data (plain-data serialization sweep).

    Raw subtrees (game_results, histories, inbox, ...) carry live
    objects: GameSim game_stats hold simulation enums
    (TrendDirection/DevelopmentPhase/PredictionAccuracy), staged
    callables ride on shims, defaultdict factories are lambdas.
    Under pickle those broke saves after games began; under PDSS
    they fail the data-only allowlist. Allowlisted game objects are
    shallow-copied with sanitized state (identity sharing preserved
    via memo, live objects never mutated); disallowed enums become
    their name, disallowed objects become a ref/plain dict, and
    callables become None."""
    import collections as _coll
    import datetime as _dt
    import decimal as _dec
    import fractions as _frac
    import uuid as _uuid
    from multiplayer.snapshot import _class_allowed
    _pass_types = (_dt.datetime, _dt.date, _dt.time, _dt.timedelta,
                   _dec.Decimal, _uuid.UUID, _frac.Fraction,
                   bytes, bytearray)
    memo = {}

    def conv(obj, depth=0):
        ty = type(obj)
        if obj is None or ty in (str, int, float, bool):
            return obj
        if depth > 40:
            return None
        oid = id(obj)
        hit = memo.get(oid)
        if hit is not None:
            return hit
        if ty in _pass_types:
            return obj
        if ty is dict:
            # Identity-preserving, copy-on-write: a subtree that is
            # already plain data is returned as-is instead of copied
            # (beta8), and no items list / all() scan is built for
            # the unchanged common case (beta9). Save graphs are
            # mostly serializer-built plain dicts/lists; the encoder
            # never mutates its input, and shared refs stay shared.
            out = None
            for k, v in obj.items():
                nk = k if type(k) in (str, int) or isinstance(k, (str, int)) \
                    else conv(k, depth + 1)
                nv = v if v is None or type(v) in (str, int, float, bool) \
                    else conv(v, depth + 1)
                if nk is not k or nv is not v:
                    if out is None:
                        out = dict(obj)
                    if nk is not k:
                        del out[k]
                    out[nk] = nv
            if out is None:
                memo[oid] = obj
                return obj
            memo[oid] = out
            return out
        if ty is list:
            out = None
            for i, v in enumerate(obj):
                nv = v if v is None or type(v) in (str, int, float, bool) \
                    else conv(v, depth + 1)
                if nv is not v:
                    if out is None:
                        out = list(obj)
                    out[i] = nv
            if out is None:
                memo[oid] = obj
                return obj
            memo[oid] = out
            return out
        if isinstance(obj, Enum):
            if _class_allowed(ty.__module__, ty.__qualname__):
                return obj
            return obj.name
        if isinstance(obj, dict):
            items = [(k if isinstance(k, (str, int))
                      else conv(k, depth + 1), conv(v, depth + 1))
                     for k, v in obj.items()]
            out = dict(items)
            memo[oid] = out
            if ty is _coll.defaultdict:
                factory = obj.default_factory
                if factory is None or (isinstance(factory, type)
                                       and factory in (int, float, str,
                                                       bool, list, dict,
                                                       set)):
                    dd = _coll.defaultdict(factory)
                    dd.update(out)
                    memo[oid] = dd
                    return dd
            return out
        if isinstance(obj, (tuple, set, frozenset)):
            out = ty([conv(v, depth + 1) for v in obj])
            memo[oid] = out
            return out
        if callable(obj):
            return None
        if _class_allowed(ty.__module__, ty.__qualname__):
            state = getattr(obj, "__dict__", None)
            if isinstance(state, dict):
                new_state = {k: conv(v, depth + 1)
                             for k, v in state.items()}
                if all(new_state[k] is v for k, v in state.items()):
                    memo[oid] = obj
                    return obj
                clone = _copy.copy(obj)
                memo[oid] = clone
                clone.__dict__ = new_state
                return clone
            memo[oid] = obj
            return obj
        # Disallowed live object: keep a resolvable reference where
        # one exists, else its plain state, else its string form.
        team_name = getattr(obj, "team_name", None)
        if isinstance(team_name, str) and hasattr(obj, "roster"):
            ref = {"__team_ref__": team_name}
            memo[oid] = ref
            return ref
        full_name = getattr(obj, "full_name", None)
        if isinstance(full_name, str) and hasattr(obj, "id"):
            ref = {"__player_ref__": getattr(obj, "id"),
                   "full_name": full_name}
            memo[oid] = ref
            return ref
        state = getattr(obj, "__dict__", None)
        if isinstance(state, dict) and state:
            out = {}
            memo[oid] = out
            for k, v in state.items():
                if not k.startswith("_"):
                    out[k] = conv(v, depth + 1)
            return out
        return str(obj)

    return conv(data)


def _serialize_ufa_considerations(league):
    try:
        from ufa_consideration import serialize_considerations
        return serialize_considerations(league)
    except Exception:
        return []


def decode_save_bytes(blob: bytes):
    """Decode ONE save blob exactly once, safely.

    PDSS envelope -> data-only decode. Legacy gzip/raw pickle (old
    saves, old checkpoints, old MP fallback files) -> restricted
    unpickler (plain types + allowlisted game classes only), so a
    crafted legacy file referencing os/subprocess/eval is rejected
    before anything in it can run. There is deliberately no
    try-gzip-then-try-raw double load: the format is sniffed from
    the magic bytes and decoded a single time.
    """
    from multiplayer import snapshot as _snap
    if not blob:
        raise SaveSerializationError("empty save file")
    blob = bytes(blob)
    if _snap.is_envelope(blob):
        return _snap.decode_snapshot_local(blob)
    return _snap.decode_legacy_restricted(blob)


def read_save_file(filepath: str):
    """Read + safely decode one .hm file (see decode_save_bytes)."""
    with open(filepath, "rb") as fh:
        return decode_save_bytes(fh.read())


def _enum_from_name_or_value(enum_cls, value, default=None):
    """Resolve an enum from a member, its NAME, or its VALUE.

    Serializers write ``.name``; older/other writers wrote the value
    (e.g. PlayerPosition 'C', StaffRole 'Head Coach'). Accept both --
    name-only lookup silently reset those to the default.
    """
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        member = enum_cls.__members__.get(value)
        if member is not None:
            return member
        for member in enum_cls:
            if str(member.value) == value:
                return member
    else:
        for member in enum_cls:
            if member.value == value:
                return member
    return default


# PlayerPotential (player_development_system) rides in player rows as
# ``potential_info`` (set lazily by pipeline_live weekly development;
# older code also assigned it to ``potential``). It is a dataclass of
# plain int fields, so new saves carry it as a plain dict -- the
# data-only PDSS codec then never needs the live class, and the
# snapshot allowlist entry for it exists only so legacy pickle saves
# still decode. Restore rebuilds the object: consumers call
# ``potential_info.get_potential_for_attribute(...)``.
_POTENTIAL_KEYS = ('potential_info', 'potential')

_PROPERTY_KEYS_CACHE = {}


def _property_keys(cls):
    """Property names on cls (cached). Bulk __dict__ restore must
    never bypass a property setter/getter-only property, so rows
    carrying one of these keys take the original setattr loop."""
    hit = _PROPERTY_KEYS_CACHE.get(cls)
    if hit is None:
        hit = frozenset(
            k for klass in cls.__mro__ for k, v in vars(klass).items()
            if isinstance(v, property))
        _PROPERTY_KEYS_CACHE[cls] = hit
    return hit


def _potential_fields():
    from dataclasses import fields as _dc_fields
    from player_development_system import PlayerPotential
    return PlayerPotential, tuple(f.name for f in _dc_fields(
        PlayerPotential))


def _serialize_potential(value):
    """PlayerPotential (or an already-plain dict) -> {field: int}.

    Fail loud on any other shape: silently dropping or passing a
    live object through is what broke save/load when the data-only
    allowlist rejected the class.
    """
    cls, names = _potential_fields()
    if isinstance(value, cls):
        raw = {name: getattr(value, name) for name in names}
    elif isinstance(value, dict):
        raw = value
    else:
        raise SaveSerializationError(
            f'cannot serialize potential {value!r}: expected '
            f'PlayerPotential or plain dict')
    out = {}
    for name in names:
        if name not in raw:
            continue
        v = raw[name]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise SaveSerializationError(
                f'cannot serialize potential field {name}={v!r}: '
                f'not a number')
        out[name] = int(v)
    unknown = set(raw) - set(names)
    if unknown:
        raise SaveSerializationError(
            f'cannot serialize potential: unknown fields '
            f'{sorted(unknown)!r}')
    return out


def _restore_potential(value):
    """Plain dict (new saves) -> PlayerPotential; a live
    PlayerPotential (legacy pickle decode) passes through."""
    cls, names = _potential_fields()
    if isinstance(value, cls):
        return value
    if isinstance(value, dict):
        kwargs = {}
        for name in names:
            v = value.get(name)
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                kwargs[name] = _clamp_num(v, 1, 100, 60)
        return cls(**kwargs)
    return value


def _atomic_write_bytes(filepath, blob: bytes):
    """Write ``blob`` to ``filepath`` atomically (tmp + fsync + replace)."""
    directory = os.path.dirname(os.path.abspath(filepath))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=directory,
        prefix=os.path.basename(filepath) + ".",
        suffix=".tmp")
    try:
        raw = os.fdopen(fd, "wb")
        try:
            raw.write(blob)
            raw.flush()
            os.fsync(raw.fileno())
        finally:
            raw.close()
        if os.path.getsize(tmp) <= 0:
            raise OSError(f"empty save write to {tmp}")
        os.replace(tmp, filepath)
        # Best-effort directory fsync so the rename itself survives a
        # power loss (POSIX; a no-op where directories can't be opened).
        try:
            _dfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(_dfd)
            finally:
                os.close(_dfd)
        except OSError:
            pass
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _atomic_write_pickle(filepath, data, compress=True):
    """Back-compat name: writes a data-only PDSS envelope now.

    ``compress`` is accepted and ignored (the envelope is already
    zlib-compressed). No new save is ever written as pickle.
    """
    _atomic_write_bytes(filepath, encode_save_bytes(data))
    write_save_metadata_sidecar(filepath, data)


# -- save-list metadata sidecar (Lane B) --------------------------------
# get_save_files() is stat-only by design (decoding every .hm to list
# them is slow), so Team/Game date showed "Unknown" for every row.
# A tiny JSON sidecar next to each .hm carries the real values,
# written at save time; legacy saves get one cached decode on first
# list (cached_save_metadata) and are stat+sidecar ever after.
# The sidecar is a cache only -- validated against size+mtime, and
# the .hm itself stays authoritative (Properties/load re-read it).

def save_metadata_sidecar_path(filepath):
    return str(filepath) + ".meta.json"


def _metadata_from_save_data(data):
    if not isinstance(data, dict):
        return {}
    enhanced = data.get("enhanced_data") or {}
    return {
        "user_team": data.get("user_team") or "",
        "game_date": str(data.get("game_date")
                         or data.get("current_date") or "")[:10],
        "season_year": data.get("season_year"),
        "version": data.get("version") or "",
        "timestamp": data.get("timestamp") or "",
        "description": (enhanced.get("description", "")
                        if isinstance(enhanced, dict) else ""),
        "category": (enhanced.get("category", "")
                     if isinstance(enhanced, dict) else ""),
    }


def write_save_metadata_sidecar(filepath, data):
    """Best-effort sidecar write; never fails the save itself."""
    try:
        meta = _metadata_from_save_data(data)
        if not meta.get("user_team") and not meta.get("game_date"):
            return False
        st = os.stat(filepath)
        meta["_size"] = st.st_size
        meta["_mtime"] = st.st_mtime
        import json as _json
        _atomic_write_bytes(save_metadata_sidecar_path(filepath),
                            _json.dumps(meta).encode("utf-8"))
        return True
    except Exception:
        return False


def read_save_metadata_sidecar(filepath):
    """Sidecar dict if present AND still matching the .hm, else None."""
    try:
        import json as _json
        with open(save_metadata_sidecar_path(filepath),
                  "r", encoding="utf-8") as fh:
            meta = _json.load(fh)
        st = os.stat(filepath)
        if (meta.get("_size") != st.st_size
                or abs(float(meta.get("_mtime") or 0) - st.st_mtime) > 1.0):
            return None
        return meta
    except Exception:
        return None


def cached_save_metadata(filepath):
    """Real {user_team, game_date, ...} for one save: sidecar if
    fresh, else one safe decode whose result is cached to the
    sidecar. {} when the file is unreadable (caller shows —)."""
    meta = read_save_metadata_sidecar(filepath)
    if meta is not None:
        return meta
    try:
        data = read_save_file(filepath)
    except Exception:
        return {}
    meta = _metadata_from_save_data(data)
    if meta.get("user_team") or meta.get("game_date"):
        write_save_metadata_sidecar(filepath, data)
    return meta


# Serializes save-data creation / save / load process-wide. Autosave
# runs on a background thread while manual saves, checkpoints and the
# MP snapshot worker serialize the same live objects from other
# threads (and several GameSaveManager instances wrap the same game:
# app, SaveLoadView, recovery), so an instance lock would not cover
# the races that matter. RLock: same-thread re-entry is harmless.
_SAVE_SERIALIZE_LOCK = threading.RLock()


def _show_save_error(title, text):
    """messagebox.showerror, main thread only.

    save_game() is called from the autosave background thread, where
    touching Tk can hang or crash the interpreter; off the main thread
    the failure is logged/printed instead of dialogued.
    """
    logger.error("%s: %s", title, text)
    print(f"{title}: {text}")
    if threading.current_thread() is not threading.main_thread():
        return
    # Native (Qt) first: Tk popup_system crashes headless/no-display and
    # must never take the save-error path down with it.
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is not None:
            QMessageBox.critical(None, title, text)
            return
    except Exception:
        pass
    try:
        messagebox.showerror(title, text)
    except Exception:
        pass  # already printed/logged above — visible, not silent


# Lineup slots hold live Player objects in heterogeneous shapes: nested
# {'Forwards': [[LW, C, RW], ...], 'Defense': [...], 'Goalies': [...]},
# PP/PK dicts of lists, and flat sim keys (F1_LW, D1_L, G1, ...). They are
# serialized recursively with each player replaced by a marker dict
# carrying only the player ID, and re-linked by ID on restore (the roster
# is rebuilt as new objects, so identity must be re-established by ID).
_LINEUP_PLAYER_KEY = "__player_id__"


def _lineup_pid(value):
    """Normalized int player id, or None (ids arrive int or str)."""
    pid = getattr(value, "id", value)
    if isinstance(pid, bool):
        return None
    if isinstance(pid, int):
        return pid
    if isinstance(pid, str) and pid.strip().lstrip("-").isdigit():
        return int(pid)
    return None


def _serialize_lineup(value, valid_ids=None):
    """Recursively replace Player objects in a lineup with ID markers.

    valid_ids (the team's own roster/AHL/prospect ids) prunes stale
    slots at SAVE time: a traded/retired/expired player left in a
    lineup dict used to be written out and then "repaired" on every
    load (4119 missing-id repairs on the deep-playtest final load).
    Pruned slots become None / dropped keys, same shape as restore.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            sv = _serialize_lineup(v, valid_ids)
            if sv is None and v is not None and not isinstance(
                    v, (dict, list, tuple)):
                continue  # stale/ghost flat slot: drop the key
            out[k] = sv
        return out
    if isinstance(value, (list, tuple)):
        return [_serialize_lineup(v, valid_ids) for v in value]
    pid = _lineup_pid(value)
    if pid is not None and (valid_ids is None or pid in valid_ids):
        return {_LINEUP_PLAYER_KEY: pid}
    # Unknown object / player no longer on this team: drop it rather
    # than pickle a live object or write a slot load must repair.
    return None


def _restore_lineup(value, players_by_id, _missing=None):
    """Inverse of _serialize_lineup; unknown IDs become None / dropped keys.

    List positions are preserved (None placeholder) so line shapes survive;
    dict entries pointing at a vanished player are dropped so flat sim
    keys never dress a ghost. Missing ids are collected into _missing
    (caller logs ONE aggregate line per team, not one per slot).
    """
    if isinstance(value, dict):
        if set(value.keys()) == {_LINEUP_PLAYER_KEY}:
            pid = _lineup_pid(value[_LINEUP_PLAYER_KEY])
            hit = players_by_id.get(pid)
            if hit is None and _missing is not None:
                _missing.append(pid)
            return hit
        out = {}
        for k, v in value.items():
            restored = _restore_lineup(v, players_by_id, _missing)
            if restored is None and isinstance(v, dict) \
                    and set(v.keys()) == {_LINEUP_PLAYER_KEY}:
                continue
            out[k] = restored
        return out
    if isinstance(value, (list, tuple)):
        return [_restore_lineup(v, players_by_id, _missing)
                for v in value]
    return value


# Attributes that were 1-50 scale in save version 1.x and are 1-100 in 2.0+.
# Used by the legacy save migrator to scale old saves up (x2, clamped 1-100).
MIGRATE_50_TO_100_ATTRS = frozenset([
    'acceleration', 'adaptability', 'aggressiveness', 'agility', 'anticipation',
    'backhand', 'balance', 'bodycheck', 'breakaway_skill', 'breakout_passes',
    'checking', 'coachability', 'composure', 'confidence', 'consistency',
    'creativity', 'decision_making', 'defensive_awareness', 'deflections',
    'deking', 'determination', 'discipline', 'durability', 'endurance',
    'faceoff_wins', 'faceoffs', 'first_pass', 'flair', 'focus', 'forechecking',
    'glove_hand', 'goaltending', 'hockey_iq', 'important_matches', 'leadership',
    'line_chemistry', 'loose_puck', 'off_the_puck', 'offensive_awareness',
    'one_timer', 'passing', 'passing_accuracy', 'passing_creativity',
    'pokecheck', 'positioning', 'potential', 'pressure_player', 'puck_handling',
    'puck_protection', 'rebound_control', 'reflexes', 'screen_shots',
    'shooting', 'shooting_accuracy', 'shooting_power', 'shot_blocking',
    'skating', 'slapshot', 'speed', 'stamina', 'stick_side', 'stickhandling',
    'strength', 'team_chemistry', 'teamwork', 'vision', 'work_ethic',
    'work_rate', 'wristshot',
])

SAVE_VERSION_100_SCALE = '2.0'
# Schema: 1=legacy (pre-scale-stamp), 2=2.0/100-scale, 3=integrity
# fingerprint + pool-exact validation (Sprint2). Version string stays
# '2.0' so older builds still open schema-3 saves (extra keys ignored).
SAVE_SCHEMA_CURRENT = 3


def _pool_fingerprint_v1(save_data):
    """Legacy (v1) fingerprint, kept only to verify old saves."""
    counts, entries = {}, []
    league = (save_data or {}).get('league') or {}
    for team in league.get('teams') or []:
        if not isinstance(team, dict):
            continue
        for bucket in ('roster', 'ahl_roster', 'prospects'):
            rows = team.get(bucket) or []
            counts[bucket] = counts.get(bucket, 0) + len(rows)
            entries += [f"{bucket}:{r.get('id')}" for r in rows
                        if isinstance(r, dict)]
    for bucket, rows in (('free_agents', (save_data or {}).get('free_agents')),
                         ('draft_prospects', league.get('draft_prospects'))):
        rows = rows or []
        counts[bucket] = len(rows)
        entries += [f"{bucket}:{r.get('id')}" for r in rows
                    if isinstance(r, dict)]
    counts['teams'] = len(league.get('teams') or [])
    digest = hashlib.sha256(
        '\n'.join(sorted(entries)).encode()).hexdigest()
    return {'counts': counts, 'pool_sha256': digest}


_FP_VOLATILE = {
    "morale", "mesh_form", "form", "condition", "fatigue", "energy",
    "injury_status", "injured", "injury_days", "games_missed",
    "current_point_streak", "current_goal_streak", "recent_game_grades",
    "stats", "season_history", "career_history", "game_log",
}


def _fp_row_digest(row):
    """Canonical digest of a player/staff row's authored fields.

    Binds attributes, potential, age and contract terms into the
    save fingerprint (v3): hand-editing a decoded save's ratings
    now fails validation instead of loading clean. Volatile form/
    morale/stats fields are excluded. Tamper-evidence, not a
    signature -- the codec ships in the client.
    """
    parts = []
    for k in sorted(row):
        if k in _FP_VOLATILE:
            continue
        v = row[k]
        if isinstance(v, dict):
            if k == "contract":
                parts += [f"contract.{ck}={v[ck]!r}"
                          for ck in sorted(v)
                          if isinstance(v[ck], (int, float, str, bool))
                          or v[ck] is None]
            continue
        if isinstance(v, (int, float, str, bool)) or v is None:
            parts.append(f"{k}={v!r}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _pick_fp_entries(save_data):
    """Canonical draft-pick inventory entries for fingerprint v4.

    One entry per pick copy: holder + identity (year/round/original
    team) + current team + pick id + protection/condition/trade
    provenance. Derived slot fields (overall_pick/projected_overall)
    are excluded -- they move with standings and are not authored.
    Picks may be DraftPick objects or plain dicts and year keys may
    be strings after a JSON round-trip; both forms canonicalize
    identically so save-time and verify-time digests agree.
    """
    entries = []
    league = (save_data or {}).get('league') or {}
    for team in league.get('teams') or []:
        if not isinstance(team, dict):
            continue
        holder = team.get('team_name')
        dp = team.get('draft_picks') or {}
        if not isinstance(dp, dict):
            continue
        for yr, rows in dp.items():
            for pick in rows or []:
                def _f(k, d=None, _p=pick):
                    return (_p.get(k, d) if isinstance(_p, dict)
                            else getattr(_p, k, d))
                try:
                    py = int(_f('year', yr))
                except (TypeError, ValueError):
                    py = _f('year', yr)
                try:
                    pr = int(_f('round'))
                except (TypeError, ValueError):
                    pr = _f('round')
                entries.append(
                    f"{holder}:pick:{py}:{pr}:"
                    f"{_f('original_team')}:{_f('current_team')}:"
                    f"{_f('id')}:{_f('protection', '') or ''}:"
                    f"{bool(_f('is_conditional', False))}:"
                    f"{_f('condition', '') or ''}:"
                    f"{_f('traded_from', '') or ''}")
    return entries


def _pool_fingerprint(save_data, _bind_picks=True):
    """Fingerprint v4: v3 pool binding + draft-pick inventory.

    v3 bound player/staff authored fields but never picks, so an
    edited save could duplicate a 1st-rounder onto five clubs and
    validate clean (restore dedupe was the only guard). v4 adds one
    entry per pick copy (see _pick_fp_entries) and a draft_picks
    count. v1/v2/v3 saves still verify against their own version
    (see _pool_fingerprint_v3) and are re-stamped v4 on next save;
    pre-fix saves carrying duplicate picks therefore still load
    (restore dedupe repairs them loudly) instead of failing
    integrity.
    """
    counts, entries = {}, []
    league = (save_data or {}).get('league') or {}
    for team in league.get('teams') or []:
        if not isinstance(team, dict):
            continue
        tname = team.get('team_name')
        for bucket in ('roster', 'ahl_roster', 'prospects'):
            rows = team.get(bucket) or []
            counts[bucket] = counts.get(bucket, 0) + len(rows)
            entries += [f"{tname}:{bucket}:{r.get('id')}:"
                        f"{_fp_row_digest(r)}"
                        for r in rows if isinstance(r, dict)]
        staff = team.get('staff') or []
        counts['staff'] = counts.get('staff', 0) + len(staff)
        entries += [f"{tname}:staff:{r.get('id')}:{_fp_row_digest(r)}"
                    for r in staff if isinstance(r, dict)]
    for bucket, rows in (('free_agents', (save_data or {}).get('free_agents')),
                         ('draft_prospects', league.get('draft_prospects')),
                         ('free_agent_staff', league.get('free_agent_staff'))):
        rows = rows or []
        counts[bucket] = len(rows)
        entries += [f"{bucket}:{r.get('id')}:{_fp_row_digest(r)}"
                    for r in rows if isinstance(r, dict)]
    for _bucket in ('undrafted_pool', 'draft_reentries'):
        _rows = league.get(_bucket) or []
        if _rows:
            counts[_bucket] = len(_rows)
            entries += [f"{_bucket}:{r.get('id')}:{_fp_row_digest(r)}"
                        for r in _rows if isinstance(r, dict)]
    if _bind_picks:
        _picks = _pick_fp_entries(save_data)
        counts['draft_picks'] = len(_picks)
        entries += _picks
    counts['teams'] = len(league.get('teams') or [])
    meta = (f"user_team={(save_data or {}).get('user_team')}\n"
            f"current_date={(save_data or {}).get('current_date')}\n"
            f"season_year={league.get('season_year')}\n")
    digest = hashlib.sha256(
        (meta + '\n'.join(sorted(entries))).encode()).hexdigest()
    return {'version': 4 if _bind_picks else 3, 'counts': counts,
            'pool_sha256': digest,
            'rng_sha256': _rng_fingerprint(save_data)}


def _pool_fingerprint_v3(save_data):
    """Legacy v3 fingerprint (no pick binding), kept so v3 saves
    still verify; they are re-stamped v4 on their next save."""
    return _pool_fingerprint(save_data, _bind_picks=False)


def _pool_fingerprint_v2(save_data):
    """Legacy v2 fingerprint, kept so v2 saves still verify."""
    counts, entries = {}, []
    league = (save_data or {}).get('league') or {}
    for team in league.get('teams') or []:
        if not isinstance(team, dict):
            continue
        tname = team.get('team_name')
        for bucket in ('roster', 'ahl_roster', 'prospects'):
            rows = team.get(bucket) or []
            counts[bucket] = counts.get(bucket, 0) + len(rows)
            entries += [f"{tname}:{bucket}:{r.get('id')}"
                        for r in rows if isinstance(r, dict)]
        staff = team.get('staff') or []
        counts['staff'] = counts.get('staff', 0) + len(staff)
    for bucket, rows in (('free_agents', (save_data or {}).get('free_agents')),
                         ('draft_prospects', league.get('draft_prospects')),
                         ('free_agent_staff', league.get('free_agent_staff'))):
        rows = rows or []
        counts[bucket] = len(rows)
        entries += [f"{bucket}:{r.get('id')}" for r in rows
                    if isinstance(r, dict)]
    # Undrafted + rights re-entry pools: bound into the fingerprint
    # only when non-empty, so saves written before they were
    # serialized (no key) still verify against their stored v2
    # fingerprint.
    for _bucket in ('undrafted_pool', 'draft_reentries'):
        _rows = league.get(_bucket) or []
        if _rows:
            counts[_bucket] = len(_rows)
            entries += [f"{_bucket}:{r.get('id')}" for r in _rows
                        if isinstance(r, dict)]
    counts['teams'] = len(league.get('teams') or [])
    meta = (f"user_team={(save_data or {}).get('user_team')}\n"
            f"current_date={(save_data or {}).get('current_date')}\n"
            f"season_year={league.get('season_year')}\n")
    digest = hashlib.sha256(
        (meta + '\n'.join(sorted(entries))).encode()).hexdigest()
    return {'version': 2, 'counts': counts, 'pool_sha256': digest,
            'rng_sha256': _rng_fingerprint(save_data)}


def _rng_fingerprint(save_data):
    """Digest binding rng_seed + rng_state into the integrity block.

    The pool fingerprint alone left the RNG fields editable: swapping
    rng_state in a save file was an undetected reroll. Tamper-evident
    like the pool hash (an informed editor can recompute either), not
    a signature. Client-bound snapshots blank the RNG fields and drop
    this digest (multiplayer.snapshot.strip_mp_tokens); the signed
    envelope authenticates those. Pre-existing saves have no
    rng_sha256 and validate as legacy (see validate_save_data).
    """
    sd = save_data or {}
    state = sd.get('rng_state')
    if isinstance(state, dict):
        internal = state.get('internal') or []
        state_s = (f"{state.get('version')}:{len(internal)}:"
                   + ','.join(str(x) for x in internal)
                   + f":{state.get('gauss_next')}")
    else:
        state_s = repr(state)
    return hashlib.sha256(
        f"rng_seed={sd.get('rng_seed')}\n{state_s}".encode()
    ).hexdigest()

def validate_save_data(save_data):
    """Pure structural validation; (ok, errors, warnings). No mutation.

    Rejects future versions/schemas and integrity mismatches BEFORE
    restore touches live state. Legacy saves (no integrity block)
    load with a warning and are stamped by migrate_save_data."""
    errors, warnings = [], []
    if not isinstance(save_data, dict) or not save_data:
        return False, ['save data is not a non-empty dict'], warnings
    version = save_data.get('version', '1.0')
    # Audit2 #8 fail-closed: garbage version used to parse as (0,)
    # = ancient, which + missing scale stamp triggered 50->100
    # doubling.  Unparseable version / mistyped scale are errors.
    try:
        _v = _parse_version_strict(version)
    except ValueError:
        errors.append(f'unparseable save version {version!r}')
        _v = None
    if _v is not None and _v > _parse_version(SAVE_VERSION_100_SCALE):
        errors.append(f'save version {version} is newer than supported '
                      f'{SAVE_VERSION_100_SCALE}')
    if 'attribute_scale' in save_data:
        try:
            _coerce_attribute_scale(save_data.get('attribute_scale'))
        except ValueError as _se:
            errors.append(str(_se))
    schema = save_data.get('save_schema', 1)
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        errors.append(f'invalid save_schema {schema!r}')
    elif schema > SAVE_SCHEMA_CURRENT:
        errors.append(f'save_schema {schema} newer than supported '
                      f'{SAVE_SCHEMA_CURRENT}')
    league = save_data.get('league')
    if not isinstance(league, dict) or not league:
        errors.append('missing league')
        return False, errors, warnings
    teams = league.get('teams')
    if not isinstance(teams, list) or not teams:
        errors.append('league.teams missing/empty')
        return False, errors, warnings
    # A player id may live in exactly ONE pool. Duplicates across
    # roster/AHL/prospects/free-agents/draft are corruption (identity
    # splits on restore), so they are errors, not warnings -- the old
    # check only warned, and never looked at FA/draft cross-pool dups.
    seen = {}

    def _check_pool(rows, where):
        if rows is None:
            return
        if not isinstance(rows, list):
            errors.append(f'{where} not a list')
            return
        for r in rows:
            if not isinstance(r, dict) or r.get('id') is None:
                errors.append(f'{where} player without id')
            elif r['id'] in seen:
                errors.append(f"duplicate player {r['id']} in both "
                              f"{seen[r['id']]} and {where}")
            else:
                seen[r['id']] = where

    team_names = set()
    for team in teams:
        if not isinstance(team, dict) or not team.get('team_name'):
            errors.append('team entry without team_name')
            continue
        if team['team_name'] in team_names:
            errors.append(f"duplicate team {team['team_name']!r}")
        team_names.add(team['team_name'])
        for bucket in ('roster', 'ahl_roster', 'prospects'):
            _check_pool(team.get(bucket, []),
                        f"{team['team_name']}.{bucket}")
    _check_pool(save_data.get('free_agents'), 'free_agents')
    _check_pool(league.get('draft_prospects'), 'draft_prospects')
    _check_pool(league.get('undrafted_pool'), 'undrafted_pool')
    _check_pool(league.get('draft_reentries'), 'draft_reentries')
    user_team = save_data.get('user_team')
    if user_team and team_names and user_team not in team_names:
        errors.append(f'user_team {user_team!r} is not a league team')
    integrity = save_data.get('integrity')
    if integrity is None:
        warnings.append('legacy save: no integrity block')
    elif not isinstance(integrity, dict):
        errors.append('integrity block is not a dict')
    else:
        # Each save verifies against its own fingerprint version
        # (v4 also binds draft picks; v3 attributes/contracts;
        # v2/v1 legacy) and is re-stamped v4 on its next save.
        _ver = integrity.get('version')
        expected = (_pool_fingerprint(save_data) if _ver == 4
                    else _pool_fingerprint_v3(save_data) if _ver == 3
                    else _pool_fingerprint_v2(save_data) if _ver == 2
                    else _pool_fingerprint_v1(save_data))
        if integrity.get('pool_sha256') != expected['pool_sha256'] or \
                integrity.get('counts') != expected['counts']:
            errors.append('integrity mismatch: player pools/ratings differ from '
                          'the fingerprint written at save time')
        # RNG binding: present on new saves, absent on legacy saves
        # (and on client-bound MP snapshots, which blank the RNG).
        if 'rng_sha256' in integrity and \
                integrity.get('rng_sha256') != _rng_fingerprint(save_data):
            errors.append('integrity mismatch: RNG seed/state differ '
                          'from the fingerprint written at save time')
    return not errors, errors, warnings


def migrate_save_data(save_data):
    """Idempotent in-place migration to current schema. Returns notes.

    Stamps schema, drops a decided playoff bracket that survived into
    the new season (July+ of season_year: champion already recorded;
    keeping it re-crowns the same champion -- champion-repeat red)."""
    notes = []
    if not isinstance(save_data, dict):
        return notes
    if save_data.get('save_schema') != SAVE_SCHEMA_CURRENT:
        save_data['save_schema'] = SAVE_SCHEMA_CURRENT
        notes.append('stamped save_schema=3')
    try:
        league = save_data.get('league') or {}
        bracket = league.get('playoff_bracket') or {}
        date_s = str(save_data.get('current_date') or '')[:10]
        sy = int(league.get('season_year') or 0)
        if bracket.get('champion') and len(date_s) == 10:
            y, m = int(date_s[:4]), int(date_s[5:7])
            bseason = bracket.get('season_year')
            if (bseason is not None and int(bseason) < sy) or \
                    (bseason is None and y == sy and m >= 7):
                league['playoff_bracket'] = None
                notes.append('dropped stale decided playoff bracket')
    except Exception:
        pass
    return notes


def _parse_version(v):
    """Parse a version string into a comparable tuple of ints.

    Legacy lenient form (garbage -> (0,)); validation/migration gates
    must use _parse_version_strict instead (audit2 #8)."""
    try:
        return tuple(int(x) for x in str(v).split('.'))
    except (ValueError, AttributeError):
        return (0,)


def _parse_version_strict(v):
    """Version tuple or ValueError.  Fail-closed gate form."""
    if isinstance(v, bool) or v is None:
        raise ValueError(f'unparseable save version {v!r}')
    parts = str(v).strip().split('.')
    if not parts or any(not p.isdigit() for p in parts):
        raise ValueError(f'unparseable save version {v!r}')
    return tuple(int(p) for p in parts)


def _coerce_attribute_scale(stamped):
    """attribute_scale stamp -> int in {50, 100} or ValueError.

    A digit string ("100") coerces (it used to raise raw TypeError
    in the >= comparison); anything else is corruption, not a guess."""
    if isinstance(stamped, bool):
        raise ValueError(f'invalid attribute_scale {stamped!r}')
    if isinstance(stamped, str) and stamped.strip().isdigit():
        stamped = int(stamped.strip())
    if stamped not in (50, 100):
        raise ValueError(
            f'invalid attribute_scale {stamped!r} (expected 50 or 100)')
    return int(stamped)


def should_migrate_50_to_100(save_data: dict) -> bool:
    """Decide whether a save needs the legacy 1-50 -> 1-100 attribute migration.

    The attribute_scale stamp is authoritative: a save stamped 100 was written
    by the 1-100 engine and must NEVER migrate, even if its version string
    predates the 2.0 stamp fix. (Sep-2026 saves were written with
    version='1.0' + attribute_scale=100; the old version-only check doubled
    their already-modern attributes toward 100 on every load -- the
    double-migration corruption. See fix-save-double-migration.)
    """
    version = (save_data or {}).get('version', '1.0')
    stamped_scale = (save_data or {}).get('attribute_scale')
    if stamped_scale is not None:
        # Fail-closed (audit2 #8): mistyped/garbage stamp raises
        # instead of raw TypeError or a guessed migration.
        return _coerce_attribute_scale(stamped_scale) == 50
    # No stamp: version decides, but garbage version raises instead
    # of parsing as ancient and doubling attributes.
    return _parse_version_strict(version) < _parse_version(
        SAVE_VERSION_100_SCALE)


class GameSaveManager:
    """Manages saving and loading of complete game states"""
    
    def __init__(self, game_manager):
        self.game_manager = game_manager
        self._save_directory = None
        self._autosave_settings_dir = None
        # Beta11 lane J: anchor saves to the app folder, never the
        # process cwd. A relative "saves" meant launching from a
        # shortcut/other folder (or any code path that chdir'd) wrote
        # careers into a different saves/ than the Load screen read --
        # "No saves found" after playing. Tests/tools may still assign
        # save_directory explicitly after construction.
        # Lane K: careers live in user_data_dir()/saves (outside the
        # install folder when frozen). Anchoring to dirname(__file__)
        # put them in <install>/_internal/saves in the one-folder
        # build; one update moved them into .rollback and the next
        # deleted .rollback. Legacy locations are rescued into
        # user_data_dir() at launch and before every update
        # (user_paths.migrate_legacy_user_data). Dev tree unchanged:
        # user_data_dir() is the repo root there.
        import user_paths as _user_paths
        self.save_directory = _user_paths.saves_dir()
        # Native autosave (fresh-audit fix2 lane B): game-day based,
        # persisted in <save_directory>/autosave_settings.json.
        # Defaults below are overwritten by load_autosave_settings()
        # at the end of __init__ when a settings file exists.
        self.autosave_enabled = True
        self.autosave_frequency = 7  # GAME days between autosaves
        self.last_autosave = None  # real-time stamp of last save_game
        self.last_autosave_game_date = None  # date of last autosave
        
        # Ensure save directory exists
        if not os.path.exists(self.save_directory):
            os.makedirs(self.save_directory)
        # Legacy migration flag (set when loading a pre-2.0 save)
        self._migrate_50_to_100 = False
        # Set by _detect_scale_corruption() when a loaded save's attributes
        # look maxed-out by the old double-migration bug (load-time warning).
        self._scale_corruption_detected = False
        self._scale_corruption_detail = ""
        # Partial-restore surfacing: warnings collected during the
        # last _restore_game_state, and the last load's outcome.
        self._restore_warnings = []
        self._last_load_warnings = []
        self._last_load_error = ""
        # Mirror for saves: the Qt UI reads this instead of
        # guessing why save_game returned False (disk full vs
        # advance-running vs permission read very differently).
        self._last_save_error = ""
        self.load_autosave_settings()
    
    @property
    def save_directory(self):
        return self._save_directory

    @save_directory.setter
    def save_directory(self, value):
        self._save_directory = value
        # Settings belong to the directory: reassigning it (tests/
        # tools) reloads enabled/frequency/last-game-date from the
        # new dir instead of silently keeping the old dir's values.
        if getattr(self, "_autosave_settings_dir", None) is not None \
                and self._autosave_settings_dir != value:
            self.autosave_enabled = True
            self.autosave_frequency = 7
            self.last_autosave_game_date = None
            self.load_autosave_settings()

    def create_save_data(self, strip_mp_tokens: bool = False) -> Dict[str, Any]:
        """Serialized snapshot; see _create_save_data_impl.

        Held under _SAVE_SERIALIZE_LOCK so a checkpoint/autosave/
        snapshot on a worker thread cannot interleave with a manual
        save or a load mutating the same live objects.
        """
        with _SAVE_SERIALIZE_LOCK:
            return self._create_save_data_impl(
                strip_mp_tokens=strip_mp_tokens)

    def state_provider_blob(self, strip_mp_tokens: bool = True) -> bytes:
        """Data-only snapshot bytes for an MP host state_provider.

        Client-bound by default (strip_mp_tokens=True): GM rejoin
        tokens never leave the host. Lane-A/Qt wiring is one line::

            blob = game.save_manager.state_provider_blob()

        replacing gzip.compress(pickle.dumps(create_save_data())).
        net_host decodes the envelope locally, strips again
        (fail-closed), and re-signs for the wire.
        """
        return encode_save_bytes(
            self.create_save_data(strip_mp_tokens=strip_mp_tokens))

    def _assert_serialized_counts(self, save_data, strip_mp_tokens):
        """Pool-exact gate: serialized counts must equal live counts.

        Any serializer that dropped a team/player/staff member fails
        the save loudly here instead of writing a truncated career.
        Also fail-closed token check for client-bound snapshots.
        """
        gm = getattr(self.game_manager, 'game_manager',
                     self.game_manager)
        league = getattr(gm, 'league', None) or getattr(
            self.game_manager, 'league', None)
        if league is None:
            raise SaveSerializationError('no league to serialize')
        data_league = save_data.get('league') or {}
        teams = data_league.get('teams') or []
        live_teams = list(getattr(league, 'teams', None) or [])
        if len(teams) != len(live_teams):
            raise SaveSerializationError(
                f'team count mismatch: serialized {len(teams)} of '
                f'{len(live_teams)} teams')
        for live, row in zip(live_teams, teams):
            for bucket in ('roster', 'ahl_roster', 'prospects',
                           'staff'):
                want = len(getattr(live, bucket, None) or [])
                got = len(row.get(bucket) or [])
                if got != want:
                    raise SaveSerializationError(
                        f'{getattr(live, "team_name", "?")}.{bucket}: '
                        f'serialized {got} of {want}')
            if strip_mp_tokens and row.get('mp_gm_token'):
                raise SaveSerializationError(
                    'mp_gm_token survived strip_mp_tokens for '
                    f'{row.get("team_name")!r}; refusing client-bound '
                    'snapshot')
        for key, live_rows in (
                ('draft_prospects',
                 getattr(league, 'draft_prospects', None)),
                ('undrafted_pool',
                 getattr(league, 'undrafted_pool', None)),
                ('draft_reentries',
                 getattr(league, 'draft_reentries', None)),
                ('free_agent_staff',
                 getattr(league, 'free_agent_staff', None)),
                ('overseas_staff',
                 getattr(league, 'overseas_staff', None))):
            want = len(live_rows or [])
            got = len(data_league.get(key) or [])
            if got != want:
                raise SaveSerializationError(
                    f'{key}: serialized {got} of {want}')

    def _create_save_data_impl(self, strip_mp_tokens: bool = False) -> Dict[str, Any]:
        """Create a complete save data structure.

        ``strip_mp_tokens``: when True, per-team ``mp_gm_token`` values are
        blanked in the returned dict. Client-bound STATE_SYNC snapshots
        MUST use this -- a GM token is the credential that reclaims a
        reserved club on rejoin, so broadcasting every token to every
        client lets any client squat any reserved team. The default
        (False) preserves host-side behavior: manual saves, autosaves and
        checkpoints keep the tokens so reservations survive a host
        restart/reload.
        """
        try:
            # Self-heal duplicate pool membership before serializing:
            # a player appended twice to one list (or left in two
            # pools by a move) made validate_save_data refuse every
            # checkpoint until the duplicate healed itself
            # (playtest 2026-12-24: Anaheim AHL dup x50 days, Dec/Jan
            # checkpoints failed). First pool wins in validation
            # order: roster > ahl > prospects > free agents > draft.
            try:
                _gm_h = getattr(self.game_manager, 'game_manager',
                                self.game_manager)
                _lg_h = getattr(_gm_h, 'league', None)
                _seen_ids = set()
                _healed = 0
                def _dedupe(lst):
                    nonlocal _healed
                    if not isinstance(lst, list):
                        return
                    _keep = []
                    for _p in lst:
                        _pid = getattr(_p, 'id', None)
                        if _pid is not None and _pid in _seen_ids:
                            _healed += 1
                            continue
                        if _pid is not None:
                            _seen_ids.add(_pid)
                        _keep.append(_p)
                    lst[:] = _keep
                for _t in (getattr(_lg_h, 'teams', None) or []):
                    for _b in ('roster', 'ahl_roster', 'prospects'):
                        _dedupe(getattr(_t, _b, None))
                _dedupe(getattr(_lg_h, 'free_agents', None))
                _dedupe(getattr(_lg_h, 'draft_prospects', None))
                _dedupe(getattr(_lg_h, 'undrafted_pool', None))
                _dedupe(getattr(_lg_h, 'draft_reentries', None))
                if _healed:
                    print(f"save self-heal: removed {_healed} duplicate "
                          f"pool membership(s) before serializing")
            except Exception:
                pass
            # News funnel: ~20 call sites append directly to the GUI's
            # news_log, bypassing add_news()'s mirror into the save-carried
            # news_stories. Merge any missing entries here so every save
            # path (quick/menu/auto/harness) keeps the full feed.
            try:
                _gm = self.game_manager
                _app = getattr(_gm, 'app', None)
                _log = getattr(_app, 'news_log', None)
                if isinstance(_log, list):
                    _stories = getattr(_gm, 'news_stories', None)
                    if _stories is None:
                        _gm.news_stories = _stories = []
                    _seen = set()
                    for _s in _stories:
                        if isinstance(_s, dict):
                            _seen.add((str(_s.get('date')), _s.get('story')))
                    for _e in _log:
                        if not isinstance(_e, dict):
                            continue
                        _d = _e.get('date')
                        _key = ((_d.isoformat() if hasattr(_d, 'isoformat')
                                 else str(_d)), _e.get('story'))
                        if _key not in _seen:
                            _seen.add(_key)
                            _stories.append({'date': _key[0],
                                             'story': _e.get('story')})
            except Exception:
                pass
            save_data = {
                'version': SAVE_VERSION_100_SCALE,
                'timestamp': datetime.now().isoformat(),
                # Attribute scale stamp: saves written by the current
                # 1-100 attribute engine carry this. The legacy-scale
                # migration must never touch a stamped save (its mean
                # heuristic misfires on modern prospect pools).
                'attribute_scale': 100,
                'game_date': self.game_manager.current_date.isoformat() if hasattr(self.game_manager, 'current_date') else None,
                'season_year': getattr(self.game_manager.league, 'season_year', 2024) if hasattr(self.game_manager, 'league') else 2024,
                'user_team': self.game_manager.user_team.team_name if hasattr(self.game_manager, 'user_team') and self.game_manager.user_team else None,
                
                # League data
                'league': self._serialize_league(
                    strip_mp_tokens=strip_mp_tokens),
                
                # Game state
                'current_date': self.game_manager.current_date.isoformat() if hasattr(self.game_manager, 'current_date') else None,
                'schedule': self._serialize_schedule(),
                'game_results': self._serialize_game_results(),
                
                # Settings and preferences
                'settings': self._get_current_settings(),
                
                # Statistics and records
                'player_stats_history': getattr(self.game_manager, 'player_stats_history', {}),
                'team_stats_history': getattr(self.game_manager, 'team_stats_history', {}),
                
                # Draft and prospects
                'draft_classes': getattr(self.game_manager, 'draft_classes', {}),
                # Scouting reports: ALL live writes go to user_team.scouting_reports
                # (beats, assignments, scout tab reads). game_manager.scouting_reports
                # is never written, so serializing it silently dropped every report
                # on save. Stored as pickle-free dicts; player/scout re-linked by id
                # on load because the league rebuilds Player/Staff objects.
                'scouting_reports': self._serialize_scouting_reports(),
                # Media storylines (Bucket 1): were never persisted — every
                # save/load wiped narrative state. Now serialized; old saves
                # default to empty list.
                'media_storylines': self._serialize_media_storylines(),
                # Scout region assignments (set_scout_region). Were never
                # serialized: every load unassigned all scouts.
                'scout_region_assignments': dict(
                    getattr(self.game_manager, 'scout_region_assignments', {}) or {}),
                # Recently-viewed players for the EHM/FM24-style comparison
                # tool (R2 revised). Stored as player IDs; old saves lack
                # the key and start with an empty list.
                'recently_viewed_players': list(
                    getattr(self.game_manager, 'recently_viewed_players', None) or []),
                # Fantasy-draft captaincy deferral: no captains until the
                # first preseason game day arms the picker. Old saves
                # default to False (no deferral window open).
                '_fantasy_draft_captaincy_deferred': bool(
                    getattr(self.game_manager, '_fantasy_draft_captaincy_deferred', False)),
                # Fantasy draft pending flag (BUG-2 fix): a mid-draft save
                # must come back with the draft still pending -- it's the
                # day-advance blocker, and the fantasy view only binds a
                # fresh draft when it's set. Old saves lack the key.
                'pending_fantasy_draft': bool(
                    getattr(self.game_manager, 'pending_fantasy_draft', False)
                    or getattr(getattr(self.game_manager, 'game_manager', None),
                               'pending_fantasy_draft', False)),
                # World detail level per league (lane D prompt 4): chosen
                # at setup, changeable in Settings. Was never serialized,
                # so every load silently reset to user-league-full /
                # others-quick. Old saves lack the key -> defaults.
                'sim_detail': dict(
                    getattr(self.game_manager, 'sim_detail', None) or {}),
                'user_league': getattr(
                    self.game_manager, 'user_league', 'NHL') or 'NHL',
                # Parked Tier-B sessions (gating pattern): resumable flows
                # such as the pre-match team talk. Whitelisted to
                # plain-data team-talk sessions only -- anything holding
                # live objects is dropped defensively so a save can never
                # break the restore. Old saves lack the key -> no sessions.
                'pending_sessions': self._serializable_team_talk_sessions(),
                
                # Free agency and waivers
                'free_agents': self._serialize_free_agents(),
                'waiver_claims': getattr(self.game_manager, 'waiver_claims', []),

                # Active training programs (Development Center)
                'training_programs': getattr(self.game_manager, 'training_programs', {}),
                
                # Trade and contract data
                'trade_history': getattr(self.game_manager, 'trade_history', []),
                'contract_negotiations': getattr(self.game_manager, 'contract_negotiations', {}),
                # Live trade negotiations (delayed AI answers, counters)
                'trade_negotiations': [
                    (n.to_dict() if hasattr(n, 'to_dict') else n)
                    for n in getattr(self.game_manager, 'trade_negotiations', []) or []
                ],
                # Deadline-day game clock (9 AM -> 3 PM ET, 30-min increments)
                'deadline_clock': dict(
                    getattr(self.game_manager, 'deadline_clock', None) or {}),
                
                # Email and communication
                'inbox_messages': getattr(self.game_manager, 'inbox_messages', []),
                'news_stories': getattr(self.game_manager, 'news_stories', []),

                # League Memory: season archive, Hall of Fame. Resolve
                # across owners (app/gm/league) -- recording historically
                # wrote the app copy while this read only the gm copy.
                'league_history': self._canonical_league_history_dict(),

                # Narrative ledger: rivalry + series memory (normalized events).
                # Resolve the canonical ledger -- it is lazily attached to
                # the GUI app via get_ledger(app), while this manager wraps
                # the inner GameManager; reading only the wrapped manager
                # silently saved {} and wiped history on load.
                'narrative_ledger': self._canonical_ledger_dict(),

                # Shot charts: replayable evidence (last 50 games)
                'shot_charts': (
                    self.game_manager.shot_chart_store.to_dict()
                    if getattr(self.game_manager, 'shot_chart_store', None) else {}
                ),

                # Coaching carousel: fired/available coaches (module 03).
                # Entries hold live coach objects, pickled like
                # coaching_staff below. Missing key = old save -> empty.
                'coach_carousel': self._serialize_coach_carousel(),
            }

            # FM-style career state (board, training, reputation, press
            # history). The headless GameManager career is a
            # SimpleNamespace shim with no to_dict -- that used to print
            # "Could not save career data: 'SimpleNamespace' object has
            # no attribute 'to_dict'" on every native save and store {}.
            # Serialize the shim's plain fields into the shape
            # CareerState.from_dict consumes; a real career object that
            # fails to_dict is a loud save failure, not a silent {}.
            gm = self.game_manager
            career = getattr(gm, 'career', None)
            if career is None:
                career = getattr(getattr(gm, 'game_manager', None),
                                 'career', None)
            if career is None:
                save_data['career_data'] = {}
            elif callable(getattr(career, 'to_dict', None)):
                save_data['career_data'] = career.to_dict()
            else:
                board = getattr(career, 'board', None)
                save_data['career_data'] = {
                    'board': {
                        k: getattr(board, k) for k in
                        ('sacked', 'last_crisis', 'season_wins',
                         'season_losses', 'season_otl', 'expectation',
                         'confidence')
                        if board is not None
                        and isinstance(getattr(board, k, None),
                                       (str, int, float, bool, type(None)))},
                    'press_history': list(
                        getattr(career, 'press_history', None) or []),
                    'prompts_enabled': bool(
                        getattr(career, 'prompts_enabled', False)),
                    '_career_shim': True,
                }

            self._assert_serialized_counts(save_data, strip_mp_tokens)
            # Career RNG (rng_state.py): seed + exact global-stream
            # position, so load -> advance reproduces the trajectory
            # in any process. Client-bound snapshots (strip_mp_tokens)
            # omit the stream position -- it would let a client predict
            # future rolls; their load derives a local seed instead.
            try:
                import rng_state as _rng_state
                _gm_rng = getattr(self.game_manager, 'game_manager',
                                  self.game_manager)
                # Client-bound snapshots omit the seed too, not just
                # the stream position: per-event seeds (watched game,
                # draft-day calls) are keyed by it, so shipping it
                # would let a client precompute those outcomes.
                save_data['rng_seed'] = (
                    None if strip_mp_tokens
                    else getattr(_gm_rng, 'rng_seed', None))
                _ai_mgr = getattr(_gm_rng, '_ai_manager', None)
                _ldd = getattr(_ai_mgr, 'last_decision_date', None) \
                    if _ai_mgr is not None else getattr(
                        _gm_rng, '_ai_last_decision_date', None)
                save_data['ai_last_decision_date'] = (
                    _ldd.isoformat() if hasattr(_ldd, 'isoformat')
                    else _ldd)
                save_data['rng_state'] = (
                    None if strip_mp_tokens
                    else _rng_state.serialize_global_state())
            except Exception:
                save_data.setdefault('rng_seed', None)
                save_data.setdefault('rng_state', None)
            # League rules chosen at career creation (GM difficulty,
            # fog of war, cap toggle). These lived only on the live
            # gm/league/process globals and were never serialized:
            # an Elite career reloaded as Normal in a fresh process,
            # and an Easy/fog-off career leaked its rules into the
            # next career loaded in the same process (league + gm
            # objects are reused across loads). Persist + restamp.
            try:
                _gm_r = getattr(self.game_manager, 'game_manager',
                                self.game_manager)
                _ss_r = getattr(_gm_r, 'startup_settings', None) or {}
                import gm_difficulty as _gmd_r
                _diff_r = _gmd_r.resolve(
                    getattr(_gm_r, 'gm_difficulty', None)
                    or getattr(getattr(_gm_r, 'league', None),
                               'gm_difficulty', None)
                    or _ss_r.get('gm_difficulty'))
                _fog_r = getattr(_gm_r, 'fog_of_war', None)
                if _fog_r is None:
                    _fog_r = _ss_r.get('fog_of_war', True)
                save_data['league_rules'] = {
                    'gm_difficulty': _diff_r,
                    'fog_of_war': bool(_fog_r),
                    'salary_cap_enabled': bool(getattr(
                        _gm_r, 'salary_cap_enabled',
                        _ss_r.get('salary_cap', True))),
                }
            except Exception:
                save_data.setdefault('league_rules', {
                    'gm_difficulty': 'Normal', 'fog_of_war': True,
                    'salary_cap_enabled': True})
            save_data['save_schema'] = SAVE_SCHEMA_CURRENT
            save_data['integrity'] = _pool_fingerprint(save_data)
            _ok, _errs, _warns = validate_save_data(save_data)
            if not _ok:
                raise SaveSerializationError(
                    'refusing to write invalid save: '
                    + '; '.join(_errs[:5]))
            return save_data

        except Exception as e:
            print(f"Error creating save data: {e}")
            raise

    def _serializable_team_talk_sessions(self):
        """Extract pickle-safe parked team-talk sessions from the app.

        Whitelisted to kind == "team_talk" and JSON-round-tripped: only
        plain data (str/float/bool/dict) survives, so a session can never
        smuggle a live widget or game object into the save.

        Gating (staff negotiate chain): kind == "staff_negotiate_chain"
        is also whitelisted -- it holds only staff IDs + result strings
        (JSON-safe by construction), so a parked chain survives save/load
        and resumes via its named resolver.
        """
        try:
            import json
            app = getattr(self, 'app', None)
            # Gating T2-Phase 2: sessions that cannot resume post-load
            # (trade_propose, draft_call) are dropped by the whitelist
            # below -- scrub their single-use waiver stamps FIRST so a
            # dead proposal spends nothing.
            try:
                from popup_system import scrub_abandoned_waiver_stamps
                scrub_abandoned_waiver_stamps(app)
            except Exception:
                pass
            _keep_kinds = ("team_talk", "staff_negotiate_chain")
            sessions = getattr(app, 'pending_sessions', None) or {}
            out = {}
            for sid, sess in sessions.items():
                try:
                    if (not isinstance(sess, dict)
                            or sess.get('kind') not in _keep_kinds):
                        continue
                    probe = json.loads(json.dumps(sess))
                    out[sid] = probe
                except Exception:
                    continue
            return out
        except Exception:
            return {}

    def _restore_team_talk_sessions(self, saved):
        """Restore parked team-talk sessions onto the app (Tier-B).

        Also restores parked staff negotiate chains (kind ==
        "staff_negotiate_chain"): no date-staleness applies (staff IDs
        revalidate against the live roster on resume), then
        rebuild_registry_from_sessions() re-registers their parked
        resume question in the pending-items registry.
        """
        app = getattr(self, 'app', None)
        if app is None or not isinstance(saved, dict):
            return
        try:
            today = None
            try:
                cd = getattr(getattr(self, 'game_manager', None),
                             'current_date', None)
                if cd is not None:
                    today = cd.isoformat() if hasattr(cd, 'isoformat') else str(cd)
            except Exception:
                today = None
            sessions = getattr(app, 'pending_sessions', None)
            if sessions is None:
                sessions = {}
                app.pending_sessions = sessions
            for sid, sess in saved.items():
                try:
                    if not isinstance(sess, dict):
                        continue
                    _kind = sess.get('kind')
                    if _kind == 'team_talk':
                        tt = sess.get('team_talk') or {}
                        if today and tt.get('date') and tt.get('date') != today:
                            continue  # stale: its game is gone
                    elif _kind == 'staff_negotiate_chain':
                        pass  # IDs revalidate on resume; no date staleness
                    else:
                        continue
                    sessions[sid] = sess
                except Exception:
                    continue
            try:
                from popup_system import rebuild_registry_from_sessions
                rebuild_registry_from_sessions(app)
            except Exception:
                pass
        except Exception:
            pass
    
    def _canonical_ledger(self):
        """Return the live narrative ledger, wherever it is attached.

        The ledger is lazily attached to the GUI app via get_ledger(app),
        but the save manager wraps the inner GameManager -- so resolve in
        order: app-attached (the live one during play), the module-global
        active ledger, then the wrapped manager's attribute.
        """
        gm = self.game_manager
        try:
            app = getattr(gm, 'app', None)
            led = getattr(app, 'narrative_ledger', None)
            if led is not None:
                return led
        except Exception:
            pass
        try:
            from narrative_ledger import active_ledger
            led = active_ledger()
            if led is not None:
                return led
        except Exception:
            pass
        return getattr(gm, 'narrative_ledger', None)

    def _canonical_league_history_dict(self):
        """League-history dict from whichever owner holds the live copy
        (app / game_manager / league), preferring the one with seasons."""
        try:
            gm = self.game_manager
            cands = [getattr(gm, 'league_history', None),
                     getattr(getattr(gm, 'app', None),
                             'league_history', None),
                     getattr(getattr(gm, 'league', None),
                             'league_history', None)]
            best = None
            for c in cands:
                if c is None:
                    continue
                if best is None or len(getattr(c, 'seasons', []) or []) \
                        > len(getattr(best, 'seasons', []) or []):
                    best = c
            return best.to_dict() if best is not None else {}
        except Exception:
            return {}

    def _canonical_ledger_dict(self):
        try:
            led = self._canonical_ledger()
            return led.to_dict() if led is not None else {}
        except Exception:
            return {}

    def _restore_canonical_ledger(self, ledger):
        """Stamp a restored ledger everywhere the game reads it from."""
        try:
            from narrative_ledger import set_active_ledger
            set_active_ledger(ledger)
        except Exception:
            pass
        try:
            self.game_manager.narrative_ledger = ledger
        except Exception:
            pass
        try:
            app = getattr(self.game_manager, 'app', None)
            if app is not None:
                app.narrative_ledger = ledger
        except Exception:
            pass

    def _serialize_gm_security(self, league) -> Dict[str, Any]:
        """{team_name: GMJobSecurity dict} for AI clubs.

        Reads the live AI manager WITHOUT triggering its lazy
        creation (a save must not initialize strategies); if the
        manager was never created this session, falls back to the
        restore stamps left on teams at load so a load->save round
        trip keeps board state. Never raises."""
        out: Dict[str, Any] = {}
        try:
            mgr = getattr(self.game_manager, '_ai_manager', None)
            security = getattr(mgr, 'gm_security', None) or {}
            for name, sec in security.items():
                to_dict = getattr(sec, 'to_dict', None)
                if callable(to_dict):
                    out[str(name)] = to_dict()
            if not out:
                for team in getattr(league, 'teams', None) or []:
                    stamp = getattr(team, '_gm_security_restore', None)
                    if isinstance(stamp, dict) and stamp.get('team_name'):
                        out[str(stamp['team_name'])] = dict(stamp)
        except Exception:
            pass
        return out

    def _restore_gm_security(self, league, league_data) -> None:
        """Stamp saved board state on teams for adoption at the
        first weekly board review (ai_gm_identity.update_job_security
        adopts team._gm_security_restore). The AI manager is
        lazy-created after load, so stamping the team is the one
        place that survives until then. Never raises."""
        try:
            saved = (league_data or {}).get('ai_gm_security', None)
            if not isinstance(saved, dict) or not saved:
                return
            for team in getattr(league, 'teams', None) or []:
                entry = saved.get(getattr(team, 'team_name', ''))
                if isinstance(entry, dict):
                    team._gm_security_restore = dict(entry)
        except Exception:
            pass

    def _serialize_decision_journal(self, league):
        try:
            import decision_journal as _dj
            _dj.drain_pending(league)
        except Exception:
            pass
        return _copy.deepcopy(
            [e for e in (getattr(league, 'decision_journal', None) or [])
             if isinstance(e, dict)])

    def _serialize_league(self, strip_mp_tokens: bool = False) -> Dict[str, Any]:
        """Serialize league data including all teams and players"""
        if not hasattr(self.game_manager, 'league') or not self.game_manager.league:
            raise SaveSerializationError(
                'cannot serialize save: game_manager has no league')
        
        league = self.game_manager.league
        league_data = {
            'league_name': getattr(league, 'league_name', 'NHL'),
            'season_year': league.season_year,
            'teams': [],  # teams is a list, not dict
            'standings': _copy.deepcopy(getattr(league, 'standings', {}) or {}),
            # Waiver priority state: spent-priority demotion list,
            # its basis key, and the previous-season final table the
            # pre-Nov-1 order reads. None was serialized, so a
            # save/load reset claim priority (claim, reload, claim
            # again from the top) and lost the final-standings basis.
            'waiver_claim_demotion': [str(n) for n in
                                      (getattr(league, '_waiver_claim_demotion', None) or [])
                                      if isinstance(n, str)],
            'waiver_priority_basis_key': getattr(
                league, '_waiver_priority_basis_key', None),
            'previous_season_standings': _copy.deepcopy(
                getattr(league, 'previous_season_standings', None) or {}),
            'previous_season_label': str(
                getattr(league, 'previous_season_label', '') or ''),
            # Host rulings (host_rulings.py): plain dicts; missing key
            # = old save -> no rulings, violations surface fresh.
            'host_rulings': [dict(r) for r in
                             (getattr(league, 'host_rulings', None)
                              or []) if isinstance(r, dict)],
            'schedule_generated': getattr(league, 'schedule_generated', False),
            # BUG-001 fix (2026-10-03): season_games_count must survive
            # save/load, or _check_season_complete falls back to 82 and the
            # season ends early with games unplayed. Old saves default 82.
            'season_games_count': getattr(league, 'season_games_count', 84),
            # Playoff seeding format (setup-only choice). Old saves default
            # to 'divisional'.
            'playoff_format': getattr(league, 'playoff_format',
                                     'divisional'),
            # Scoring Rate slider (league rule; rides STATE_SYNC to MP
            # clients). Old saves lack the key -> 1.00 on restore.
            'scoring_rate': float(getattr(league, 'scoring_rate', 1.0)
                                  or 1.0),
            # Legacy events: permanent outdoor-game memory (plain dicts).
            'outdoor_history': list(getattr(league, 'outdoor_history', []) or []),
            # All-Star rosters by season label (plain ID dicts). Missing
            # key = old save -> empty, selection runs fresh that season.
            'all_star_rosters': {str(k): dict(v) for k, v in
                                 (getattr(league, 'all_star_rosters', None) or {}).items()},
            # Rivalries & bad blood (plain dicts): brawl heat, playoff feuds,
            # declared rivalries -- "so bad blood follows people". Was never
            # serialized; every save wiped it. Missing key = old save.
            'rivalries': [dict(r) for r in
                          (getattr(league, 'rivalries', None) or [])],
            # Vezina GM vote results by season (plain dicts). Missing
            # key = old save -> the vote runs fresh that season.
            'vezina_votes': {str(k): dict(v) for k, v in
                             (getattr(league, 'vezina_votes', None) or {}).items()},
            'lottery_results': {int(k): [dict(r) for r in v]
                                for k, v in
                                (getattr(league, 'lottery_results', None) or {}).items()},
            # Cup recap idempotency: "season:champion" once the awarding
            # story has hit the inbox. Missing key = old save -> unsent.
            'cup_recap_sent': getattr(league, 'cup_recap_sent', None),
            # Awards/reputation once-per-season ledger (accolades.py):
            # must survive save/load or a reload after season end
            # re-runs reputation + major-award potential bumps.
            'awards_processed_seasons': sorted(
                int(y) for y in
                (getattr(league, 'awards_processed_seasons', None)
                 or [])),
            # AI trade market (trade_market.py): plain dicts. Missing key =
            # old save -> lazy-init on next process_market call.
            'trade_market': _copy.deepcopy(getattr(league, 'trade_market', None)),
            # Pending UFA considerations (ufa_consideration.py): plain
            # dicts, refs by id/name. Was never serialized -- pending
            # offers vanished on load. Missing key = old save -> none.
            'ufa_considerations': _serialize_ufa_considerations(league),
            # Revolutionary systems state (memory/cap/commissioner/
            # personalities/grudges/pipeline/async): plain dict, old
            # saves missing key -> lazy defaults.
            'revolutionary_state': _copy.deepcopy(
                getattr(league, 'revolutionary_state', None)),
            # AI board confidence (ai_gm_identity.GMJobSecurity per
            # club): was never serialized, so every load reset all
            # 63 AI boards to confidence 60 (lane A). Missing key =
            # old save -> fresh seats, as before.
            'ai_gm_security': self._serialize_gm_security(league),
            'trade_blocks': {str(k): list(v) for k, v in
                             (getattr(league, 'trade_blocks', None) or {}).items()},
            # Jersey ceremony schedule: absolute dates for the first
            # season's real-life retirements. Missing = old save -> the
            # real 2026-27 dates are used as fallback.
            'ceremony_schedule': [dict(c) for c in
                                  (getattr(league, 'ceremony_schedule', None)
                                   or [])],
            'lottery_held_years': sorted(getattr(league, 'lottery_held_years', None) or []),
            'intl_held': {k: sorted(v) for k, v in
                          (getattr(league, 'intl_held', None) or {}).items()},
            'intl_history': [dict(h) for h in
                             (getattr(league, 'intl_history', None) or [])],
            'intl_prep': {str(k): v for k, v in
                          (getattr(league, 'intl_prep', None) or {}).items()},
            'intl_announced': sorted(
                getattr(league, 'intl_announced', None) or []),
            'draft_held_years': list(getattr(league, 'draft_held_years', []) or []),
            # Years the draft was actually conducted (idempotency guard).
            # Missing key = old save -> empty list.
            'draft_conducted_years': sorted(
                getattr(league, 'draft_conducted_years', None) or []),
            # Draft grades history {str(year): [(team, grade, ratio)]}.
            # Missing key = old save -> empty dict.
            'draft_grades_history': {
                str(k): [[t, g, float(r)] for t, g, r in (v or [])]
                for k, v in (getattr(league, 'draft_grades_history', None)
                             or {}).items()},
            # Draft recap history {str(year)|'fantasy': recap dict} --
            # plain data by construction (draft_recap.py). Wired into
            # production beta11 (lane L: builder had zero callers and
            # the history was never saved, so Season Wrapped's draft
            # card was always empty after a reload).
            # Missing key = old save -> empty dict.
            'draft_recap_history': {
                str(k): v for k, v in
                (getattr(league, 'draft_recap_history', None)
                 or {}).items() if isinstance(v, dict)},
            # Draft pick history {str(year): [pick dicts]} -- capture
            # surface for classes after prospects move/sign/retire.
            'draft_history': {
                str(k): [dict(r) for r in (v or [])]
                for k, v in (getattr(league, 'draft_history', None)
                             or {}).items()},
            # Decision journal (trades/draft/signings/coach requests
            # with decision-day snapshots). Drain team-pending first
            # so league-less funnels survive the save. Plain dicts;
            # missing key = old save -> empty (backfilled on view).
            'decision_journal': self._serialize_decision_journal(league),
            # Universe-pack provenance (Item 3): manifest/rules/era/
            # records plain dicts. Missing key = not a pack league.
            'universe_pack': _copy.deepcopy(
                getattr(league, 'universe_pack', None)),
            # Prospect awards news + prospect-class year stamp (his draft
            # wave). Missing keys = old save -> graceful defaults.
            'prospect_awards_news': list(getattr(league, 'prospect_awards_news', []) or []),
            # ELC slide headlines from the offseason rollover (CBA 9.1(d)).
            # Missing key = old save -> empty news.
            'elc_slide_news': list(getattr(league, 'elc_slide_news', []) or []),
            # Rivalry-review verdicts from the triennial offseason review.
            # Missing key = old save -> empty news.
            'rivalry_review_news': list(getattr(league, 'rivalry_review_news', []) or []),
            # Staff breakthrough headlines from the offseason rollover.
            # Missing key = old save -> empty news.
            'staff_breakthrough_news': list(getattr(league, 'staff_breakthrough_news', []) or []),
            'draft_prospects_year': getattr(league, 'draft_prospects_year', None),
            # AHL league state (ahl_league.py): schedule/standings/
            # played/results/Calder bracket+champions. Was never
            # serialized -- every load regenerated the schedule with
            # standings reset and played empty, so all AHL games to
            # date replayed and per-player AHL stats double-counted.
            # All plain data; missing keys = old save -> backfill.
            'ahl_schedule': [list(g) for g in
                             (getattr(league, 'ahl_schedule', None) or [])],
            'ahl_schedule_season': getattr(league, 'ahl_schedule_season', None),
            'ahl_schedule_label': getattr(league, 'ahl_schedule_label', None),
            'ahl_standings': {str(k): dict(v) for k, v in
                              (getattr(league, 'ahl_standings', None)
                               or {}).items() if isinstance(v, dict)},
            'ahl_played': sorted(int(i) for i in
                                 (getattr(league, 'ahl_played', None) or [])),
            'ahl_results': [dict(r) for r in
                            (getattr(league, 'ahl_results', None) or [])
                            if isinstance(r, dict)],
            'ahl_bracket': _copy.deepcopy(
                getattr(league, 'ahl_bracket', None)),
            'ahl_champions': [dict(r) for r in
                              (getattr(league, 'ahl_champions', None) or [])
                              if isinstance(r, dict)],
            'ahl_calder_done': getattr(league, 'ahl_calder_done', None),
            # Once-per-year idempotency stamps + small plain league
            # state. None were serialized: a load re-opened training
            # camp (wiping camp ratings), re-ran camp cuts / Euro FA
            # batch / veteran conversions, and lost preseason
            # predictions + waiver-priority basis. Missing = old save.
            'league_guards': {
                k: getattr(league, k, None) for k in (
                    '_camp_opened_year', '_camp_closed_year',
                    '_euro_fa_year', '_veteran_staff_year',
                    '_veteran_staff_year_count', '_waiver_camp_year',
                    '_ahl_day_counter', 'previous_season_label')},
            'camp_scrimmage_dates': [str(d) for d in
                (getattr(league, '_camp_scrimmage_dates', None) or [])],
            'preseason_predictions': _copy.deepcopy(
                getattr(league, 'preseason_predictions', None) or {}),
            'previous_season_standings': _copy.deepcopy(
                getattr(league, 'previous_season_standings', None) or {}),
            'media_recent_faces': list(
                getattr(league, 'media_recent_faces', None) or []),
            # Draft class + staff pools. These were never serialized: every
            # save/load wiped the draft class (scouting wasted; the draft
            # regenerated a different class), all team coaches/scouts, and
            # the staff hiring pool. Missing keys = old save -> [].
            'draft_prospects': [self._serialize_player(p)
                                for p in (getattr(league, 'draft_prospects', None) or [])],
            # Undrafted re-entry pool (draft_night.process_undrafted_pool):
            # young undrafted prospects who re-enter next year's draft.
            # Was never serialized -- every save/load after the draft
            # deleted the whole re-entry class (~75 players at rollover).
            # Missing key = old save -> empty pool.
            'undrafted_pool': [self._serialize_player(p)
                               for p in (getattr(league, 'undrafted_pool', None) or [])],
            # Rights-expiry re-entries (CHL prospects whose rights
            # lapsed at rollover, folded into next draft class).
            # Same never-serialized bug class as undrafted_pool.
            'draft_reentries': [self._serialize_player(p)
                                for p in (getattr(league, 'draft_reentries', None) or [])],
            'free_agent_staff': [self._serialize_staff(s)
                                 for s in (getattr(league, 'free_agent_staff', None) or [])],
            # Overseas coaching talent. Absent in old saves -> [].
            'overseas_staff': [self._serialize_staff(s)
                               for s in (getattr(league, 'overseas_staff', None) or [])],
            'event_day_prompted': [list(p) for p in (getattr(league, 'event_day_prompted', []) or [])],
            # Dynamic salary cap system (growth history + market comps).
            # Missing key = old save -> defaults to the modern $104M cap.
            'salary_cap_system': getattr(league, 'salary_cap_system', None).to_dict()
                if getattr(league, 'salary_cap_system', None) else {},
            # Live playoff bracket (mid-tournament saves keep every game).
            # Missing key = old save -> no bracket, projections shown.
            'playoff_bracket': self._serialize_playoff_bracket(league),
            # Immortality: retired-player snapshots (HOF ballot arcs live
            # here). Was never serialized -- every save deleted them from
            # the universe. Missing key = old save -> empty.
            'retired_players': [dict(r) for r in
                                (getattr(league, 'retired_players', None) or [])],
            # History engine (records/landmarks/retired numbers/award
            # history/milestone beats) + self-repair log: plain data,
            # missing key = old save -> rebuilt at load from the save's
            # own numbers (history_engine.rebuild_from_league).
            'history_engine': _copy.deepcopy(
                getattr(league, 'history_engine', None) or {}),
            'repair_log': _copy.deepcopy(
                getattr(league, 'repair_log', None) or []),
            # Milestone idempotency: which (player, milestone) pairs already
            # got their ceremony. Without this, a load re-fires every past
            # milestone. Missing key = old save -> rebuilt from scratch.
            '_milestone_celebrated': [list(k) for k in
                                     (getattr(league, '_milestone_celebrated', None) or set())],
            # Bucket 4: carryover-chase idempotency -- which seasons already
            # got their "the chase resumes" notes. Missing = old save -> empty.
            '_milestone_carryover_noted': sorted(
                list(getattr(league, '_milestone_carryover_noted', None) or set())),
            # Draft-steal retrospective idempotency: which players already
            # got their steal story. Same bug class as milestones -- a load
            # re-fires every past retrospective without this.
            # Missing key = old save -> rebuilt from scratch.
            'steal_retro_posted': list(getattr(league, 'steal_retro_posted', None) or set()),
            # Copycat-league dynasty tracking: defending-champ identity +
            # the core systems that won. The AI GM defending-champ leash
            # and dynasty-blueprint heat read these; without them a load
            # resets both. Missing keys = old save -> fresh tracking.
            '_last_cup_champ': getattr(league, '_last_cup_champ', None),
            '_last_champ_core': sorted(getattr(league, '_last_champ_core', None) or []),
            '_blueprint_dynasties': dict(getattr(league, '_blueprint_dynasties', None) or {}),
            # Media story state: ongoing narratives, coach-vs-reporter
            # beefs, fines. Stored as plain dicts (objects rebuilt on
            # restore). Without these, media arcs vanish mid-story on load.
            # Missing keys = old save -> no active stories.
            'media_narratives': [dict(getattr(n, '__dict__', None) or {})
                                 for n in (getattr(league, 'media_narratives', None) or [])],
            'coach_media_beefs': [dict(getattr(b, '__dict__', None) or {})
                                  for b in (getattr(league, 'coach_media_beefs', None) or [])],
            'media_fines': [dict(f) for f in
                            (getattr(league, 'media_fines', None) or [])],
            # Draft Day Central deals feed (summaries). Missing = old save.
            'draft_day_deals': list(getattr(league, 'draft_day_deals', None) or []),
            # Entry-draft war-room session journal (BUG-2 fix): a mid-draft
            # save keeps the pick order, cursor, committed picks, boards
            # and RNG stream so the load resumes the SAME draft. Only a
            # live (non-completed) session is written; None otherwise.
            # Old saves lack the key -> no session.
            'entry_draft_session': self._serialize_entry_draft_session(league),
            # Fantasy draft session journal (BUG-2 fix): drafted players
            # ride on the team lists (serialized with the teams as usual);
            # only the undrafted pool + pick log + config travel here.
            # Old saves lack the key -> no session.
            'fantasy_draft_session': self._serialize_fantasy_draft_session(league),
        }
        
        # Serialize all teams. A team that fails raises (see
        # _serialize_team): never silently shrink the league.
        for team in league.teams:
            league_data['teams'].append(self._serialize_team(
                team, strip_mp_tokens=strip_mp_tokens))
        if len(league_data['teams']) != len(league.teams):
            raise SaveSerializationError(
                f"serialized {len(league_data['teams'])} of "
                f"{len(league.teams)} teams")
        return league_data
    
    def _serialize_team(self, team, strip_mp_tokens: bool = False) -> Dict[str, Any]:
        """Serialize a team including all players and stats"""
        try:
            team_data = {
                'team_name': team.team_name,
                'city': team.city,
                'roster': [self._serialize_player(p) for p in getattr(team, 'roster', [])],
                'ahl_roster': [self._serialize_player(p) for p in getattr(team, 'ahl_roster', [])],
                'prospects': [self._serialize_player(p) for p in getattr(team, 'prospects', [])],
                'coaching_staff': getattr(team, 'coaching_staff', []),
                # Team staff (coaches, scouts, development). Was never
                # serialized: every load wiped every club's staff.
                'staff': [self._serialize_staff(s)
                          for s in (getattr(team, 'staff', None) or [])],
                # Annual staff payroll budget (league-wide rule, market-tiered).
                # Absent in old saves -> tier default by club name.
                'staff_budget': int(getattr(team, 'staff_budget', 0) or 0),
                # Club finances (Item 4): the whole money state --
                # market/arena/pricing/cash/sponsorship/ledger/board/
                # history -- is one plain dict. Also player_budget,
                # bonus_spent, board_confidence and fan_sentiment,
                # which were never serialized (every load reset the
                # owner budget, board standing and fan mood).
                # Missing keys = old save -> backfilled on load.
                'club_finances': _plain_copy(
                    getattr(team, 'club_finances', None)),
                # Scout synthesis (Item 5): filed opinions, frozen
                # snapshots, reliability records -- one plain dict.
                # Missing = old save -> backfills from reports.
                'scout_synthesis': _plain_copy(
                    getattr(team, 'scout_synthesis', None)),
                'player_budget': int(getattr(team, 'player_budget', 0) or 0),
                'bonus_spent': int(getattr(team, 'bonus_spent', 0) or 0),
                'board_confidence': float(
                    getattr(team, 'board_confidence', 70.0) or 70.0),
                'fan_sentiment': float(
                    getattr(team, 'fan_sentiment', 60.0) or 60.0),
                'fan_sentiment_date': getattr(
                    team, 'fan_sentiment_date', None),
                # PD-21 ruling 5 anti-farm stamps: owner-meeting
                # cooldown (ISO date or '') + team-talk speech-
                # fatigue log (ISO dates). Absent in old saves ->
                # no cooldown / empty log, exactly previous state.
                'owner_meeting_cooldown_until': str(getattr(
                    team, 'owner_meeting_cooldown_until', '') or ''),
                'team_talk_log': [
                    d.isoformat() if hasattr(d, 'isoformat')
                    else str(d)[:10]
                    for d in (getattr(team, '_team_talk_log', None)
                              or [])][-30:],
                'fan_sentiment_trail': [dict(e) for e in
                                        (getattr(team, 'fan_sentiment_trail',
                                                 None) or [])
                                        if isinstance(e, dict)][-12:],
                'stats': self._serialize_team_stats(getattr(team, 'stats', None)),
                'salary_cap_info': getattr(team, 'salary_cap_info', {}),
                'draft_picks': getattr(team, 'draft_picks', {}),
                # D41 Phase 1: lightweight AHL standings record.
                # Absent in old saves -> ensure_ahl_record backfills.
                'ahl_record': dict(getattr(team, 'ahl_record', None) or {}),
                'trade_block': getattr(team, 'trade_block', []),
                # Scouting shortlist (trade_market.py): plain dicts.
                # Missing = old save -> empty list.
                'scout_shortlist': [dict(e) for e in
                                    (getattr(team, 'scout_shortlist', None) or [])],
                'division': getattr(team, 'division', ''),
                'conference': getattr(team, 'conference', ''),
                # League identity (NHL vs AHL). Was never serialized: every
                # load reset all 62 clubs to the dataclass default
                # ("National Hockey League"), which broke the draft lottery
                # and draft order's NHL filters on any loaded career.
                'league_name': getattr(team, 'league_name', 'National Hockey League'),
                'standings_position': getattr(team, 'standings_position', 0),
                # Season record / identity. Was never serialized: every
                # save/load (and every MP snapshot) reset all clubs to
                # 0-0-0 with no goals, and dropped the user/human flags.
                # goals_for/against are plain attributes stamped by the
                # sim (not dataclass fields), hence getattr. Missing keys
                # in old saves restore as 0/False.
                'wins': _safe_int(getattr(team, 'wins', 0)),
                'losses': _safe_int(getattr(team, 'losses', 0)),
                'ties': _safe_int(getattr(team, 'ties', 0)),
                'ot_losses': _safe_int(getattr(team, 'ot_losses', 0)),
                'games_played': _safe_int(getattr(team, 'games_played', 0)),
                'goals_for': _safe_int(getattr(team, 'goals_for', 0)),
                'goals_against': _safe_int(getattr(team, 'goals_against', 0)),
                'win_streak': _safe_int(getattr(team, 'win_streak', 0)),
                'longest_win_streak': _safe_int(
                    getattr(team, 'longest_win_streak', 0)),
                'is_user_team': bool(getattr(team, 'is_user_team', False)),
                'is_human_managed': bool(
                    getattr(team, 'is_human_managed', False)),
                # Dressed lineup as player IDs (see _serialize_lineup);
                # re-linked against the restored roster on load. Missing
                # in old saves -> empty (coach/best-lines fallback).
                'lineup': _serialize_lineup(
                    getattr(team, 'lineup', None) or {},
                    valid_ids={_lineup_pid(_p)
                               for _pool in ('roster', 'ahl_roster',
                                             'prospects')
                               for _p in (getattr(team, _pool, None)
                                          or [])} - {None}),
                'board_expectation': getattr(team, 'board_expectation', None),
                # Pre-season coach expectations meeting: the stored season
                # mandate + pending flag (+ transient UI context). Plain
                # data; old saves simply have none.
                'season_mandate': dict(getattr(team, 'season_mandate', None) or {}),
                'season_meeting_pending': bool(getattr(team, 'season_meeting_pending', False)),
                'season_meeting_context': dict(getattr(team, 'season_meeting_context', None) or {}),
                # Hot-hand audition ledger (line_chemistry.hot_hand_auditions):
                # in-flight auditions evaluated across games via start_gp.
                # Was never serialized: every save wiped the ledger, so
                # auditions never resolved after a load. Plain pid->dict
                # data; missing key = old save -> empty ledger.
                'lc_auditions': {k: dict(v) for k, v in
                                 (getattr(team, '_lc_auditions', None) or {}).items()},
                # Quarterly coach check-ins: the pending flag (+ transient
                # UI context). History lives on the mandate dict above.
                'checkin_pending': bool(getattr(team, 'checkin_pending', False)),
                'checkin_quarter': getattr(team, 'checkin_quarter', None),
                'checkin_context': dict(getattr(team, 'checkin_context', None) or {}),
                'buyout_cap_hits': {str(k): v for k, v in
                                    (getattr(team, 'buyout_cap_hits', {}) or {}).items()},
                'salary_cap': int(getattr(team, 'salary_cap', 0) or 0),
                'salary_floor': int(getattr(team, 'salary_floor', 0) or 0),
                'cap_season_year': int(getattr(team, '_cap_season_year', 0) or 0),
                # In-game retained-salary ledger (real NHL retained
                # transactions). Absent in old saves -> empty.
                'retained_salary': [dict(e) for e in
                                    (getattr(team, 'retained_salary', None) or [])],
                # Seeded real-life 2026-27 dead-cap penalties (0/absent on
                # old saves and when "start without cap penalties").
                'real_buyout_cap': int(getattr(team, 'real_buyout_cap', 0) or 0),
                'real_retained_salary': int(getattr(team, 'real_retained_salary', 0) or 0),
                'real_bonus_overage': int(getattr(team, 'real_bonus_overage', 0) or 0),
                'real_dead_cap_seeded': bool(getattr(team, 'real_dead_cap_seeded', False)),
                # Inbox (headlines, saved emails): must cross save/load and
                # multiplayer snapshots so every manager keeps their mail.
                'inbox': [m.to_dict() for m in
                          getattr(getattr(team, 'inbox', None), 'messages', []) or []],
                # Per-line matchup preferences from the lines screen.
                'line_matchups': {
                    'F': list((getattr(team, 'line_matchups', None) or {}).get('F') or [None] * 4)[:4],
                    'D': list((getattr(team, 'line_matchups', None) or {}).get('D') or [None] * 3)[:3],
                },
                # Retired numbers in the rafters. Was never serialized --
                # loads re-issued them to rookies. Missing = old save.
                'retired_numbers': [dict(r) for r in
                                    (getattr(team, 'retired_numbers', None) or [])],
                # Queued pregame ceremony (jersey retirement / HOF night).
                # Dropped on load before; the electric building never
                # happened. Missing = old save -> none pending.
                '_pending_ceremony': (dict(getattr(team, '_pending_ceremony'))
                                      if isinstance(getattr(team, '_pending_ceremony', None), dict)
                                      else None),
                # Iconic games: the franchise's remembered nights. Plain
                # dicts, capped at 30 by the writer. The per-team
                # "starred" flag is what survives seasons -- unstarred
                # entries are pruned at rollover. Missing = old save.
                'iconic_games': [dict(e) for e in
                                 (getattr(team, 'iconic_games', None) or [])
                                 if isinstance(e, dict)][:30],
                # Team dynamics feed (the Morale screen story). Capped at
                # 100 by the writer; the code promises it survives saves.
                # Missing = old save -> empty feed.
                'dynamics_log': [dict(e) for e in
                                 (getattr(team, 'dynamics_log', None) or [])][-100:],
                # Dressing-room story state: mood lines, pending talks,
                # arrival tracking. Missing = old save -> fresh room.
                'dressing_room': {
                    k: (list(v) if isinstance(v, list)
                        else (dict(v) if isinstance(v, dict) else v))
                    for k, v in (getattr(team, 'dressing_room', None) or {}).items()
                },
                # Pro-scout storyline state: steal/sell watches + filed tips
                # awaiting grading. Keys are player ids (pickle preserves
                # them); values are plain dicts. Missing = old save.
                'scout_watches': {
                    w: {k: dict(v) for k, v in
                        (getattr(team, w, None) or {}).items()}
                    for w in ('steal_watch', 'sell_watch', 'scout_buy_tips',
                              'scout_sell_tips', 'tip_ledger')
                },
                # Standing line-control decision (coach vs GM). Missing =
                # old save -> 'coach', matching the dataclass default.
                'line_control': getattr(team, 'line_control', 'coach') or 'coach',
                # Tactics choices + earned familiarity + saved preferences.
                # Missing = old save -> defaults, same as a fresh club.
                'tactics': {
                    'even_strength': getattr(team, 'tactic_even_strength', 'Balanced'),
                    'power_play': getattr(team, 'tactic_power_play', 'Offensive'),
                    'penalty_kill': getattr(team, 'tactic_penalty_kill', 'Defensive'),
                    'line_matching': getattr(team, 'tactic_line_matching', 'Standard'),
                    'forecheck': getattr(team, 'tactic_forecheck', '2-1-2'),
                    'offense': getattr(team, 'tactic_offense', 'Spread'),
                    'familiarity': float(getattr(team, 'tactics_familiarity', 85) or 85),
                    'installed_by': getattr(team, 'tactics_installed_by', None),
                    'preferred': dict(getattr(team, 'preferred_tactics', None) or {}),
                },
                # Live seven-module tactics dict (team.tactics, tactics.py)
                # -- the system the sim actually reads. The 'tactics' dict
                # above is the legacy tactic_* model, kept for compat.
                # Was never serialized: loads re-seeded identity defaults.
                # Missing in old saves -> {} (ensure_team_tactics re-seeds).
                'tactics_modules': (
                    dict(team.tactics)
                    if isinstance(getattr(team, 'tactics', None), dict)
                    else {}),
                # Parity-engine form/streak state. Missing = old save.
                '_parity_state': dict(getattr(team, '_parity_state', None) or {}),
                # Analytics-GM identity: department quality, philosophy,
                # baseline, last GM name (detects front-office changes).
                'analytics_identity': {
                    'quality': int(getattr(team, 'analytics_quality', 35) or 0),
                    'philosophy': float(getattr(team, 'analytics_philosophy', 30.0) or 0.0),
                    'baseline': float(getattr(team, 'philosophy_baseline', 30.0) or 0.0),
                    'prev_gm_name': getattr(team, '_prev_gm_name', '') or '',
                },
                # Analytics-hub snapshots (capped at 10 by the writer).
                'analytics_games': [dict(r) for r in
                                    (getattr(team, 'analytics_games', None) or [])][-10:],
                # GM name + profile. Missing = old save -> defaults.
                'gm_name': getattr(team, 'gm_name', 'General Manager') or 'General Manager',
                'gm_profile': _safe_asdict(getattr(team, 'gm_profile', None)),
                # MP GM persistence: who runs this club. Missing = old save.
                # The token is a rejoin credential: blanked when
                # strip_mp_tokens (client-bound snapshots), kept for the
                # host's own saves/checkpoints. The name is public
                # (reserved_by) and always rides along.
                'mp_gm_token': ('' if strip_mp_tokens
                                else getattr(team, 'mp_gm_token', '') or ''),
                'mp_gm_name': getattr(team, 'mp_gm_name', '') or '',
                # Offseason-program / season-goal once-per-year prompt
                # + AI auto-set stamps. Without these, every save/load
                # (and MP snapshot) re-prompts human clubs and re-runs
                # AI auto-assignment for the same summer/season.
                '_offseason_prompt_year': int(
                    getattr(team, '_offseason_prompt_year', 0) or 0),
                '_season_goals_prompt_year': int(
                    getattr(team, '_season_goals_prompt_year', 0) or 0),
                '_season_goals_auto_year': int(
                    getattr(team, '_season_goals_auto_year', 0) or 0),
                # Voluntary letter-change stamp (captaincy_change
                # cooldown). Without it, save/load resets the cooldown
                # and letters can be re-swapped for free. ISO date
                # string or None; absent in old saves -> None.
                '_captaincy_last_change': (
                    str(getattr(team, '_captaincy_last_change'))
                    if getattr(team, '_captaincy_last_change', None)
                    else None),
            }
            
            return team_data

        except SaveSerializationError:
            raise
        except Exception as e:
            logger.exception("Error serializing team %s",
                             getattr(team, 'team_name', '?'))
            raise SaveSerializationError(
                f"team {getattr(team, 'team_name', '?')!r} failed to "
                f"serialize: {e}") from e
    
    def _serialize_player(self, player) -> Dict[str, Any]:
        """Serialize a player; raise on failure (never a silent {}).

        A {} player row has no id and used to vanish from its pool on
        load while the save reported success.
        """
        if player is None or not hasattr(player, '__dict__'):
            raise SaveSerializationError(
                f'cannot serialize player {player!r}: no __dict__')
        if getattr(player, 'id', None) is None:
            raise SaveSerializationError(
                f"cannot serialize player "
                f"{getattr(player, 'full_name', player)!r}: no id")
        player_data = {}
        for key, value in player.__dict__.items():
            # Scalar fast path: specials/date/Enum are never
            # scalar-typed, and a scalar contract/stats/potential
            # falls through to plain assignment in the chain below.
            if value is None or type(value) in (str, int, float, bool):
                player_data[key] = value
            elif key == 'contract' and value:
                player_data[key] = self._serialize_contract(value)
            elif key in _POTENTIAL_KEYS and value is not None \
                    and not isinstance(value, (int, float, str, bool)):
                # PlayerPotential -> plain {field: int} dict (see
                # _serialize_potential). The int ``potential`` most
                # players carry falls through untouched below.
                player_data[key] = _serialize_potential(value)
            elif key in ('stats', 'playoff_stats', 'ahl_stats',
                         'ahl_playoff_stats') and value:
                player_data[key] = self._serialize_player_stats(value)
            elif isinstance(value, (date, datetime)):
                player_data[key] = value.isoformat()
            elif isinstance(value, Enum):
                # isinstance, not hasattr(value, 'name'): any object
                # with a .name (team/player refs, namespaces) used to
                # be corrupted into that name string.
                player_data[key] = value.name
            else:
                player_data[key] = value
        return player_data
    
    def _serialize_staff(self, staff) -> Dict[str, Any]:
        """Serialize a Staff member; raise on failure (never {})."""
        if staff is None or not hasattr(staff, '__dict__'):
            raise SaveSerializationError(
                f'cannot serialize staff {staff!r}: no __dict__')
        data = {}
        for key, value in staff.__dict__.items():
            if value is None or type(value) in (str, int, float, bool):
                data[key] = value
            elif isinstance(value, (date, datetime)):
                data[key] = value.isoformat()
            elif isinstance(value, Enum):
                data[key] = value.name
            else:
                data[key] = value
        return data

    def _restore_staff(self, staff_data: Dict[str, Any]):
        """Restore a Staff member from save data."""
        try:
            from game_classes import Staff, StaffRole
            if not staff_data:
                return None
            role = _enum_from_name_or_value(
                StaffRole, staff_data.get('role'), StaffRole.HEAD_COACH)
            staff = Staff(
                staff_data.get('first_name', ''),
                staff_data.get('last_name', ''),
                role,
            )
            if set(map(type, staff_data)) <= {str} and \
                    not (_property_keys(Staff) & staff_data.keys()):
                data = dict(staff_data)
                for _k in ('first_name', 'last_name', 'role'):
                    data.pop(_k, None)
                staff.__dict__.update(data)
                return staff
            for key, value in staff_data.items():
                if key in ('first_name', 'last_name', 'role'):
                    continue
                setattr(staff, key, value)
            return staff
        except Exception as e:
            print(f"Error restoring staff: {e}")
            return None

    def _serialize_contract(self, contract) -> Dict[str, Any]:
        """Serialize a contract; raise on failure (never {} -- a {}
        contract restores as a league-minimum 1-year deal)."""
        if contract is None or not hasattr(contract, '__dict__'):
            raise SaveSerializationError(
                f'cannot serialize contract {contract!r}: no __dict__')
        contract_data = {}
        for key, value in contract.__dict__.items():
            if value is None or type(value) in (str, int, float, bool):
                contract_data[key] = value
            elif isinstance(value, (date, datetime)):
                contract_data[key] = value.isoformat()
            elif isinstance(value, Enum):
                contract_data[key] = value.name
            else:
                contract_data[key] = value
        return contract_data
    
    def _serialize_player_stats(self, stats) -> Dict[str, Any]:
        """Serialize player statistics"""
        if stats is None:
            return {}
        if not hasattr(stats, '__dict__'):
            raise SaveSerializationError(
                f'cannot serialize player stats {stats!r}: no __dict__')
        return {k: (v.name if isinstance(v, Enum) else v)
                for k, v in stats.__dict__.items()}
    
    def _serialize_team_stats(self, stats) -> Dict[str, Any]:
        """Serialize team statistics"""
        if stats is None:
            return {}
        if not hasattr(stats, '__dict__'):
            raise SaveSerializationError(
                f'cannot serialize team stats {stats!r}: no __dict__')
        return {k: (v.name if isinstance(v, Enum) else v)
                for k, v in stats.__dict__.items()}

    def _serialize_scouting_reports(self) -> Dict[str, Any]:
        """Serialize the LIVE scouting reports (user_team.scouting_reports).

        All live writes — regional beats, pro beats, user assignments — go to
        user_team.scouting_reports; game_manager.scouting_reports is never
        written. Reports become pickle-free dicts with player/scout stored by
        id (see ScoutingReport.to_dict)."""
        try:
            user_team = getattr(self.game_manager, 'user_team', None)
            reports = getattr(user_team, 'scouting_reports', None) or {}
            out: Dict[str, Any] = {}
            for pid, rep in reports.items():
                try:
                    out[str(pid)] = rep.to_dict()
                except Exception:
                    continue
            return out
        except Exception as e:
            print(f"Error serializing scouting reports: {e}")
            return {}

    def _serialize_game_results(self):
        """Results with heavy detail bounded to the recent window.

        Live _trim_history_logs strips detail daily, but a save loaded
        from before that bound (or saved without advancing) would
        re-serialize megabytes of game_stats/event_log per season.
        Strip copies here; live dicts are not mutated. Score rows for
        the full retained history are kept."""
        results = getattr(self.game_manager, 'game_results', []) or []
        keep = 256
        heavy = ("game_stats", "event_log", "player_toi",
                 "player_fatigue", "lines", "player_ratings",
                 "notable_events", "events", "pbp_events",
                 "shift_chart", "shot_map", "detail")
        try:
            from bulk_event_model import compact_event_log
        except Exception:
            compact_event_log = None

        def _team_ref(v):
            name = getattr(v, "team_name", None)
            if isinstance(name, str) and hasattr(v, "roster"):
                return {"__team_ref__": name}
            return v

        def _player_ref(v):
            pid = getattr(v, "id", None)
            name = getattr(v, "full_name", None)
            if pid is not None and isinstance(name, str):
                pos = getattr(v, "primary_position", None)
                return {"__player_ref__": pid, "full_name": name,
                        "team_name": getattr(v, "team_name", "") or "",
                        "primary_position": str(
                            getattr(pos, "value", pos) or "")}
            return v

        def _refs(r):
            # home/away/winner carry live Team objects and each
            # game_stats row embeds a full Player: allowlisted in
            # the plain-graph sweep, so every result serialized
            # ~1.1MB of duplicate rosters/players (Oct save 5.5MB,
            # decode 7.3s for 64 preseason results). Store refs;
            # restore rebinds to live league teams/players by
            # name/id (team rebind already existed, expecting
            # __team_ref__ the serializer never emitted).
            if not isinstance(r, dict):
                return r
            out = None
            for k in ("home_team", "away_team", "winner", "loser"):
                if k in r:
                    nv = _team_ref(r[k])
                    if nv is not r[k]:
                        if out is None:
                            out = dict(r)
                        out[k] = nv
            gs = r.get("game_stats")
            if isinstance(gs, dict) and gs:
                ngs = None
                for pid, row in gs.items():
                    if isinstance(row, dict) and "player" in row:
                        nv = _player_ref(row["player"])
                        if nv is not row["player"]:
                            if ngs is None:
                                ngs = dict(gs)
                            nrow = dict(row)
                            nrow["player"] = nv
                            ngs[pid] = nrow
                if ngs is not None:
                    if out is None:
                        out = dict(r)
                    out["game_stats"] = ngs
            return out if out is not None else r

        def _compact(r):
            # Retained-window event logs ride the save lean (bulk
            # logs are born compact; spatial/quick logs and old
            # saves are not). Copy only when there is a log to
            # shrink; live dicts are never mutated.
            r = _refs(r)
            if (compact_event_log is not None
                    and isinstance(r, dict) and r.get("event_log")):
                r = dict(r)
                r["event_log"] = compact_event_log(r["event_log"])
            return r

        out = []
        for r in results[:-keep] if len(results) > keep else []:
            # Any heavy key, not just game_stats: a result carrying
            # event_log alone used to keep it forever.
            if isinstance(r, dict) and any(k in r for k in heavy):
                r = {k: v for k, v in r.items() if k not in heavy}
            out.append(_refs(r))
        out.extend(_compact(r) for r in results[-keep:])
        return out

    def _serialize_media_storylines(self) -> List[Dict[str, Any]]:
        """Serialize active media storylines (Bucket 1: cross-season bleed).

        Storylines were never persisted — every save/load wiped the narrative
        state. Now serialized as plain dicts; restored on load with old-save
        default of empty list."""
        try:
            media = getattr(self.game_manager, 'media_system', None)
            if media is None:
                # Try app-level media system
                app = getattr(self.game_manager, 'app', None)
                media = getattr(app, 'media_system', None) if app else None
            if media is None:
                return []
            storylines = getattr(media, 'storylines', []) or []
            out = []
            for s in storylines:
                try:
                    # Only persist active storylines (resolved ones are done)
                    if hasattr(s, 'is_active'):
                        # We persist all — the load restores and is_active filters
                        pass
                    out.append({
                        'id': getattr(s, 'id', ''),
                        'type': (getattr(s, 'type').name if isinstance(getattr(s, 'type', None), Enum) else str(getattr(s, 'type', ''))),
                        'title': getattr(s, 'title', ''),
                        'description': getattr(s, 'description', ''),
                        'players_involved': list(getattr(s, 'players_involved', []) or []),
                        'intensity': int(getattr(s, 'intensity', 5)),
                        'duration_days': int(getattr(s, 'duration_days', 30)),
                        'created_date': getattr(s, 'created_date', None).isoformat() if hasattr(getattr(s, 'created_date', None), 'isoformat') else str(getattr(s, 'created_date', '')),
                        'last_mentioned': getattr(s, 'last_mentioned', None).isoformat() if hasattr(getattr(s, 'last_mentioned', None), 'isoformat') else str(getattr(s, 'last_mentioned', '')),
                        'resolution': getattr(s, 'resolution', None),
                    })
                except Exception:
                    continue
            return out
        except Exception:
            return []

    def _restore_scouting_reports(self, data: Any) -> None:
        """Rebuild user_team.scouting_reports from plain dicts.

        Re-links player/scout by id against the freshly restored league (which
        rebuilds Player/Staff objects, so pickled live refs would identity-split).
        Entries whose player or scout no longer exists are dropped."""
        try:
            from game_classes import ScoutingReport
            user_team = getattr(self.game_manager, 'user_team', None)
            if user_team is None:
                return
            # Index every player the restored league knows about.
            players: Dict[Any, Any] = {}
            league = getattr(self.game_manager, 'league', None)
            if league is not None:
                for team in getattr(league, 'teams', []) or []:
                    for attr in ('roster', 'ahl_roster', 'prospects'):
                        for p in getattr(team, attr, None) or []:
                            players[getattr(p, 'id', None)] = p
                for p in getattr(league, 'draft_prospects', None) or []:
                    players[getattr(p, 'id', None)] = p
            for p in getattr(self.game_manager, 'free_agents', None) or []:
                players[getattr(p, 'id', None)] = p
            staff_by_id = {getattr(s, 'id', None): s
                           for s in getattr(user_team, 'staff', None) or []}
            restored: Dict[Any, Any] = {}
            for pid_key, rep_data in (data or {}).items():
                if not isinstance(rep_data, dict):
                    continue
                player = players.get(rep_data.get('player_id'))
                scout = staff_by_id.get(rep_data.get('scout_id'))
                if player is None or scout is None:
                    continue
                rep = ScoutingReport.from_dict_with_refs(rep_data, player, scout)
                if rep is None:
                    continue
                # Key by the live player id so lookups match report.player.id.
                restored[getattr(player, 'id', pid_key)] = rep
            user_team.scouting_reports = restored
        except Exception as e:
            print(f"Error restoring scouting reports: {e}")

    def _restore_media_storylines(self, data: Any) -> None:
        """Rebuild media_system.storylines from plain dicts.

        Restores MediaStoryline objects; old saves lack the key and start
        with an empty list. Never raises."""
        try:
            if not isinstance(data, list):
                return
            from media_system import MediaStoryline, StorylineType
            from datetime import date
            media = getattr(self.game_manager, 'media_system', None)
            if media is None:
                app = getattr(self.game_manager, 'app', None)
                media = getattr(app, 'media_system', None) if app else None
            if media is None:
                return
            restored = []
            for d in data:
                try:
                    if not isinstance(d, dict):
                        continue
                    # Parse type enum
                    type_name = d.get('type', '')
                    try:
                        stype = StorylineType[type_name] if type_name else StorylineType.BREAKOUT
                    except (KeyError, AttributeError):
                        stype = StorylineType.BREAKOUT
                    # Parse dates
                    def _parse_date(v):
                        try:
                            if hasattr(v, 'year'):
                                return v
                            return date.fromisoformat(str(v)[:10])
                        except Exception:
                            return date.today()
                    sl = MediaStoryline(
                        id=str(d.get('id', '')),
                        type=stype,
                        title=str(d.get('title', '')),
                        description=str(d.get('description', '')),
                        players_involved=list(d.get('players_involved', []) or []),
                        intensity=int(d.get('intensity', 5)),
                        duration_days=int(d.get('duration_days', 30)),
                        created_date=_parse_date(d.get('created_date')),
                        last_mentioned=_parse_date(d.get('last_mentioned')),
                        resolution=d.get('resolution'),
                    )
                    restored.append(sl)
                except Exception:
                    continue
            media.storylines = restored
        except Exception:
            pass

    def _serialize_schedule(self) -> list:
        """Serialize the game schedule"""
        try:
            if not hasattr(self.game_manager, 'league') or not hasattr(self.game_manager.league, 'schedule'):
                return []
            
            schedule_data = []
            for game in self.game_manager.league.schedule:
                try:
                    if isinstance(game, dict):
                        game_date = game.get('date')
                        home_team = game.get('home_team')
                        away_team = game.get('away_team')
                        league = game.get('league', '')
                        # Skip special events here (handled separately)
                        if home_team == 'NHL_EVENT' or away_team == 'NHL_EVENT':
                            continue
                    elif isinstance(game, (tuple, list)) and len(game) >= 3:
                        game_date, home_team, away_team = game[0], game[1], game[2]
                        if home_team == 'NHL_EVENT':
                            # NHL special events (All-Star, draft, etc.): serialize
                            # the event metadata so they survive the round-trip.
                            # away_team slot holds the metadata dict.
                            meta = away_team if isinstance(away_team, dict) else {}
                            schedule_data.append({
                                'date': game_date.isoformat() if hasattr(game_date, 'isoformat') else str(game_date),
                                'home_team': 'NHL_EVENT',
                                'away_team': 'NHL_EVENT',
                                'league': '',
                                'event_type': meta.get('type'),
                                'event_title': meta.get('title'),
                                'event_description': meta.get('description'),
                                'nhl_event': True,
                            })
                            continue
                        league = getattr(home_team, 'league_name', '')
                        league = {'National Hockey League': 'NHL',
                                  'American Hockey League': 'AHL'}.get(league, league)
                    else:
                        continue
                    schedule_data.append({
                        'date': game_date.isoformat() if hasattr(game_date, 'isoformat') else str(game_date),
                        'home_team': home_team.team_name if hasattr(home_team, 'team_name') else str(home_team),
                        'away_team': away_team.team_name if hasattr(away_team, 'team_name') else str(away_team),
                        'league': league,
                        # Preseason stamp: exhibitions must survive the
                        # round-trip or a reloaded September career sims them
                        # as real games (standings + stats). Additive.
                        'preseason': bool(game.get('preseason')) if isinstance(game, dict) else False,
                        # Legacy events: the outdoor-game stamp rides along
                        # (plain dicts -- JSON/pickle safe).
                        'outdoor': game.get('outdoor') if isinstance(game, dict) else None,
                        # BUG-002 fix (2026-10-03): playoff stamps must survive
                        # the round-trip, or reloaded playoff games lose
                        # their flag -> _simulate_playoff_day skips them
                        # (stall) and the slate audit counts them as
                        # regular-season games (false shortfall).
                        'playoff': bool(game.get('playoff')) if isinstance(game, dict) else False,
                        'event_type': game.get('event_type') if isinstance(game, dict) else None,
                        'series_id': game.get('series_id') if isinstance(game, dict) else None,
                        'series_game': game.get('series_game') if isinstance(game, dict) else None,
                        'round_name': game.get('round_name') if isinstance(game, dict) else None,
                        'round_key': game.get('round_key') if isinstance(game, dict) else None,
                        'marquee': bool(game.get('marquee')) if isinstance(game, dict) else False,
                        'hype_tags': list(game.get('hype_tags') or []) if isinstance(game, dict) else [],
                        # Played flag: must survive the round-trip or reloaded
                        # schedules forget which games were already played
                        # (46 played playoff games lost it in sweep Run 11).
                        'played': bool(game.get('played')) if isinstance(game, dict) else False,
                        # Score/OT/SO/watched stamps: dropping them
                        # reopened played games (preseason included)
                        # as unplayed after reload / MP STATE_SYNC.
                        'home_score': game.get('home_score') if isinstance(game, dict) else None,
                        'away_score': game.get('away_score') if isinstance(game, dict) else None,
                        'overtime': bool(game.get('overtime')) if isinstance(game, dict) else False,
                        'shootout': bool(game.get('shootout')) if isinstance(game, dict) else False,
                        'watched': bool(game.get('watched')) if isinstance(game, dict) else False,
                    })
                except (AttributeError, TypeError, IndexError) as e:
                    # Log skipped games instead of silently dropping them;
                    # a schedule round-trip must not lose games.
                    print(f"WARNING: Skipping unschedulable game during save: {game!r} ({e})")
                    continue
            
            return schedule_data
            
        except Exception as e:
            print(f"Error serializing schedule: {e}")
            return []
    
    def _serialize_free_agents(self) -> list:
        """Serialize free agents; raise on any failure.

        Previously ANY exception returned [] -- the whole FA pool
        silently vanished from the save. Per-player failures now
        abort the save loudly, and the serialized count is asserted
        against the expected deduped, non-rostered pool.
        """
        gm = getattr(self.game_manager, 'game_manager',
                     self.game_manager)
        pools = []
        for src in (getattr(getattr(gm, 'league', None),
                            'free_agents', None),
                    getattr(gm, 'free_agents', None)):
            if src:
                pools += list(src)
        # Pool-exact: dedupe by PLAYER id (distinct objects for the
        # same man in league/gm pools duplicated him) and exclude
        # anyone rostered/draft-pool (he belongs to that bucket).
        rostered = set()
        league = getattr(gm, 'league', None)
        for t in getattr(league, 'teams', None) or []:
            for lst in ('roster', 'ahl_roster', 'prospects'):
                rostered.update(getattr(p, 'id', None)
                                for p in getattr(t, lst, None) or [])
        rostered.update(getattr(p, 'id', None) for p in
                        getattr(league, 'draft_prospects', None) or [])
        expected, seen = [], set()
        for p in pools:
            k = getattr(p, 'id', None)
            if k is None:
                raise SaveSerializationError(
                    f'free agent {p!r} has no id; refusing to drop '
                    'him silently from the save')
            if k not in seen and k not in rostered:
                seen.add(k)
                expected.append(p)
        out = []
        for p in expected:
            try:
                row = self._serialize_player(p)
            except Exception as e:
                raise SaveSerializationError(
                    f"free agent {getattr(p, 'full_name', p)!r} "
                    f"(id={p.id}) failed to serialize: {e}") from e
            if row.get('id') != p.id:
                raise SaveSerializationError(
                    f'free agent id mismatch: {row.get("id")!r} != '
                    f'{p.id!r}')
            out.append(row)
        if len(out) != len(expected):
            raise SaveSerializationError(
                f'free-agent pool truncated: serialized {len(out)} '
                f'of {len(expected)}')
        return out
    
    def _serialize_coach_carousel(self) -> list:
        """Serialize the coaching carousel (module 03, Wave 2).

        Entries hold live coach objects; the data-only envelope carries
        them the same way it carries team coaching_staff. Old saves
        simply lack the key. Fail loud: a silent [] wiped the carousel.
        """
        try:
            import dressing_room as _dr
            return [dict(e) for e in (getattr(_dr, "COACH_CAROUSEL", []) or [])]
        except Exception as e:
            raise SaveSerializationError(
                f"coach carousel failed to serialize: {e}") from e

    def _restore_coach_carousel(self, entries) -> None:
        """Restore the coaching carousel into the live module list."""
        try:
            import dressing_room as _dr
            _dr.COACH_CAROUSEL[:] = list(entries or [])
        except Exception as e:
            self._note_restore_warning(
                f"coach carousel restore failed: {e}")

    def _get_current_settings(self) -> Dict[str, Any]:
        """Get current game settings"""
        try:
            settings = {}
            
            # Get settings from the main game manager
            if hasattr(self.game_manager, 'settings'):
                settings.update(self.game_manager.settings)
            
            # Get UI settings if available
            if hasattr(self.game_manager, 'ui_settings'):
                settings.update(self.game_manager.ui_settings)
            
            return settings
            
        except Exception as e:
            print(f"Error getting settings: {e}")
            return {}
    
    def _advance_in_progress_elsewhere(self) -> bool:
        """True when a day-advance worker owns the live state.

        simulate_day runs on a worker thread (progress dialog can be
        X-closed, leaving it running unattended); a manual save/load
        from the UI thread then serializes/swaps half-advanced state
        (date moved, games/standings not yet). Refuse instead. The
        autosave hook fires inside simulate_day on the same thread,
        so it is unaffected."""
        try:
            _gm = getattr(self.game_manager, 'game_manager',
                          self.game_manager)
            _tid = getattr(_gm, '_advance_thread_id', None)
            return (_tid is not None
                    and _tid != threading.get_ident())
        except Exception:
            return False

    def save_game(self, filename: Optional[str] = None, compress: bool = True) -> bool:
        """Save the complete game state to a file (atomic, serialized).

        The whole create+write runs under _SAVE_SERIALIZE_LOCK so two
        saves to the same path (manual vs autosave thread) cannot land
        out of order, older data replacing newer.
        """
        if self._advance_in_progress_elsewhere():
            self._last_save_error = (
                "Save refused: a day advance is still running; "
                "wait for it to finish, then save again.")
            print(self._last_save_error)
            return False
        with _SAVE_SERIALIZE_LOCK:
            _ok = self._save_game_impl(filename, compress=compress)
        if _ok:
            self._last_save_error = ""
        # Lane B RSS: create_save_data builds a full graph copy;
        # without this the allocator keeps those arenas and RSS
        # ratchets up at every save (~+50-110MB measured at S10).
        try:
            from game_manager import release_allocator_memory
            release_allocator_memory()
        except Exception:
            pass
        return _ok

    def _save_game_impl(self, filename: Optional[str] = None, compress: bool = True) -> bool:
        try:
            if not filename:
                # Generate default filename
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                user_team = "Unknown"
                if hasattr(self.game_manager, 'user_team') and self.game_manager.user_team:
                    user_team = self.game_manager.user_team.team_name.replace(" ", "_")
                
                filename = f"{user_team}_{timestamp}.hm"
            
            filepath = os.path.join(self.save_directory, filename)
            
            # Create save data
            save_data = self.create_save_data()

            # Atomic write (unique tmp in same dir + os.replace): a crash
            # mid-save must not corrupt the previous save at this path.
            _atomic_write_pickle(filepath, save_data, compress=compress)

            print(f"Game saved successfully to: {filepath}")
            self.last_autosave = datetime.now()
            return True
            
        except Exception as e:
            # Log the full traceback to a file: on the built Windows exe,
            # stdout is invisible, so a save crash otherwise leaves no
            # signature. This file is what we ask for in a crash report.
            try:
                import traceback as _tb
                _log = os.path.join(self.save_directory, "save_crash_log.txt")
                with open(_log, "a", encoding="utf-8") as _f:
                    _f.write(f"\n=== {datetime.now().isoformat()} "
                             f"save failed: {e!r} ===\n")
                    _tb.print_exc(file=_f)
            except Exception:
                pass
            self._last_save_error = f"Failed to save game: {e}"
            print(f"Error saving game: {e}")
            _show_save_error("Save Error", f"Failed to save game: {str(e)}")
            return False
    
    def save_enhanced_game(self, filename: str, compress: bool = True, enhanced_data: dict = None, custom_filepath: str = None) -> bool:
        """Save with enhanced metadata (atomic, serialized; see save_game)."""
        if self._advance_in_progress_elsewhere():
            self._last_save_error = (
                "Save refused: a day advance is still running; "
                "wait for it to finish, then save again.")
            print(self._last_save_error)
            return False
        with _SAVE_SERIALIZE_LOCK:
            _ok = self._save_enhanced_game_impl(
                filename, compress=compress,
                enhanced_data=enhanced_data,
                custom_filepath=custom_filepath)
        if _ok:
            self._last_save_error = ""
        return _ok

    def _save_enhanced_game_impl(self, filename: str, compress: bool = True, enhanced_data: dict = None, custom_filepath: str = None) -> bool:
        try:
            filepath = custom_filepath or os.path.join(self.save_directory, filename)
            
            # Create enhanced save data
            save_data = self.create_save_data()
            
            # Add enhanced metadata
            if enhanced_data:
                save_data['enhanced_data'] = enhanced_data
                save_data['enhanced_version'] = '2.0'
            
            # Save screenshot if requested
            if enhanced_data and enhanced_data.get('screenshot', False):
                try:
                    screenshot_data = self._capture_screenshot()
                    if screenshot_data:
                        save_data['screenshot'] = screenshot_data
                except Exception as e:
                    print(f"Failed to capture screenshot: {e}")
            
            # Atomic write, same as save_game (see _atomic_write_pickle).
            _atomic_write_pickle(filepath, save_data, compress=compress)

            print(f"Enhanced game saved successfully to: {filepath}")
            self.last_autosave = datetime.now()
            return True
            
        except Exception as e:
            self._last_save_error = f"Failed to save game: {e}"
            print(f"Error saving enhanced game: {e}")
            _show_save_error("Save Error", f"Failed to save game: {str(e)}")
            return False
    
    def _capture_screenshot(self):
        """Capture a screenshot of the main window for save preview"""
        try:
            # This would capture a screenshot of the main window
            # For now, return None as this requires additional implementation
            return None
        except Exception as e:
            print(f"Screenshot capture failed: {e}")
            return None
    
    def _load_save_metadata(self, filepath: str) -> dict:
        """Return metadata fields from ONE save file.

        Decodes the file once via decode_save_bytes (PDSS data-only,
        or restricted unpickler for legacy saves) -- a crafted .hm
        cannot execute code here. Still a full decode, so only for
        explicit single-file actions; get_save_files() does not.
        """
        try:
            try:
                save_data = read_save_file(filepath)
            except Exception as e:
                print(f"Save metadata unreadable for {filepath}: {e}")
                logger.warning("save metadata decode failed %s: %s",
                               filepath, e)
                return None
            
            if save_data:
                # Return only metadata, not the full game data
                metadata = {
                    'version': save_data.get('version', 'Unknown'),
                    'timestamp': save_data.get('timestamp', 'Unknown'),
                    'user_team': save_data.get('user_team', 'Unknown'),
                    'season_year': save_data.get('season_year', 'Unknown'),
                    'game_date': save_data.get('game_date', 'Unknown'),
                    'enhanced_data': save_data.get('enhanced_data', {}),
                    'enhanced_version': save_data.get('enhanced_version', '1.0')
                }
                return metadata
            
            return None
            
        except Exception as e:
            print(f"Error loading save metadata: {e}")
            return None
    
    def get_save_files(self) -> list:
        """List save files (newest first) from filesystem metadata only.

        This is the ONE definition (a later, poorer duplicate used to
        shadow an enhanced version). It merges both: main directory plus
        categorized subdirectories, with every key the file-list UI reads
        (description/team/game_date/category/is_autosave) -- but it does
        NOT unpickle each save to fill description/team/game_date. The
        enhanced version did exactly that via _load_save_metadata():
        opening the load screen fully unpickled every .hm file, which is
        both slow (full league per save) and an RCE surface for any
        planted/corrupt file in saves/. Those fields stay at their
        'Unknown'/'' defaults here; per-file detail is available on
        explicit request via _load_save_metadata(). The checkpoints/
        subdir is excluded: crash checkpoints are not manual saves.
        """
        save_files = []

        try:
            self._scan_directory_for_saves(self.save_directory, save_files)

            if os.path.isdir(self.save_directory):
                for item in sorted(os.listdir(self.save_directory)):
                    if item == "checkpoints":
                        continue
                    item_path = os.path.join(self.save_directory, item)
                    if os.path.isdir(item_path):
                        self._scan_directory_for_saves(
                            item_path, save_files, category=item)

        except Exception as e:
            print(f"Error scanning save files: {e}")
            logger.exception("Error scanning save files")

        save_files.sort(key=lambda x: x['modified'], reverse=True)
        return save_files

    def _scan_directory_for_saves(self, directory: str, save_files: list, category: str = "General"):
        """Append one entry per .hm file in ``directory`` (stat only)."""
        try:
            for filename in os.listdir(directory):
                if not filename.endswith('.hm'):
                    continue
                filepath = os.path.join(directory, filename)
                try:
                    stat = os.stat(filepath)
                except OSError as e:
                    logger.warning("Skipping unreadable save %s: %s",
                                   filepath, e)
                    continue
                _meta = read_save_metadata_sidecar(filepath) or {}
                save_files.append({
                    'filename': filename,
                    'filepath': filepath,
                    'size': stat.st_size,
                    'modified': datetime.fromtimestamp(stat.st_mtime),
                    'is_autosave': 'autosave' in filename.lower(),
                    'category': _meta.get('category') or category,
                    'description': _meta.get('description') or '',
                    'team': _meta.get('user_team') or 'Unknown',
                    'game_date': _meta.get('game_date') or 'Unknown',
                })
        except OSError as e:
            # Missing/unreadable directory (e.g. no saves yet) is not an
            # error worth a traceback; other callers still get [].
            logger.warning("Error scanning directory %s: %s", directory, e)
    
    def load_game(self, filepath: str, quiet: bool = False) -> bool:
        """Load a complete game state from a file.

        Serialized under _SAVE_SERIALIZE_LOCK: a load swaps the whole
        league, so it must not interleave with an autosave/checkpoint
        serializing the pre-load objects. ``quiet=True`` suppresses
        the error/info dialogs (the caller reports instead) -- used
        by checkpoint recovery, which may try several snapshots and
        must not stack a dialog per failed attempt. The scale-
        corruption warning is never suppressed.
        """
        if self._advance_in_progress_elsewhere():
            self._last_load_error = (
                "Load refused: a day advance is still running; "
                "wait for it to finish.")
            print(self._last_load_error)
            return False
        with _SAVE_SERIALIZE_LOCK:
            _ok = self._load_game_impl(filepath, quiet=quiet)
        try:
            from game_manager import release_allocator_memory
            release_allocator_memory()
        except Exception:
            pass
        return _ok

    def _load_game_impl(self, filepath: str, quiet: bool = False) -> bool:
        try:
            if not os.path.exists(filepath):
                None if quiet else messagebox.showerror("Load Error", f"Save file not found: {filepath}")
                return False
            
            # Single safe decode: PDSS data-only for new saves,
            # restricted unpickler for legacy pickle saves. The old
            # gzip-then-raw double pickle.load executed a crafted
            # file twice and validated only after execution.
            try:
                save_data = read_save_file(filepath)
            except Exception as e:
                msg = (f"Failed to load save file (rejected safely, "
                       f"nothing was applied): {e}")
                self._last_load_error = msg
                print(msg); logger.error(msg)
                None if quiet else messagebox.showerror("Load Error", msg)
                return False
            
            if not save_data:
                None if quiet else messagebox.showerror("Load Error", "Invalid save file format")
                return False
            _ok, _errs, _warns = validate_save_data(save_data)
            for _w in _warns:
                print(f"Save validation warning: {_w}")
            if not _ok:
                _msg = "Save failed validation: " + "; ".join(_errs[:5])
                print(_msg); logger.error(_msg)
                None if quiet else messagebox.showerror("Load Error", _msg)
                return False
            migrate_save_data(save_data)

            # Pre-load snapshot for rollback: a partial/failed restore
            # must not leave a half-swapped world behind. If the
            # current state cannot be snapshotted we say so loudly
            # and proceed (the user asked for this load), but a
            # failure then cannot be rolled back.
            _pre_load = None
            _pre_load_note = ""
            try:
                _lg = getattr(self.game_manager, 'league', None)
                if _lg is not None and getattr(_lg, 'teams', None):
                    _pre_load = self.create_save_data()
            except Exception as _pe:
                _pre_load_note = (f"pre-load snapshot failed ({_pe}); "
                                  "rollback unavailable for this load")
                print(f"WARNING: {_pre_load_note}")
                logger.error(_pre_load_note)

            success = self._restore_game_state(save_data)
            self._last_load_warnings = list(
                getattr(self, '_restore_warnings', []) or [])
            if _pre_load_note:
                self._last_load_warnings.append(_pre_load_note)
            if not success and _pre_load is not None:
                # Roll back to the pre-load world, loudly.
                print("Load failed partway; rolling back to the "
                      "pre-load state...")
                try:
                    _rolled = self._restore_game_state(_pre_load)
                except Exception as _re:
                    _rolled = False
                    print(f"Rollback raised: {_re}")
                    logger.exception("pre-load rollback failed")
                _msg = ("Load failed and "
                        + ("the previous game was restored."
                           if _rolled else
                           "ROLLBACK ALSO FAILED -- the current state "
                           "may be partial; load a known-good save or "
                           "restart before playing on."))
                self._last_load_error = _msg
                print(_msg); logger.error(_msg)
                None if quiet else messagebox.showerror("Load Error", _msg)
                return False
            
            if success:
                print(f"Game loaded successfully from: {filepath}")
                if self._last_load_warnings:
                    _wmsg = (f"Loaded with {len(self._last_load_warnings)} "
                             "warning(s) -- some state may be missing:\n"
                             + "\n".join(
                                 f"- {w}" for w in
                                 self._last_load_warnings[:8]))
                    print(_wmsg); logger.warning(_wmsg)
                    try:
                        None if quiet else messagebox.showwarning(
                            "Load Complete With Warnings", _wmsg)
                    except Exception:
                        pass
                else:
                    try:
                        None if quiet else messagebox.showinfo("Load Complete", "Game loaded successfully!")
                    except Exception:
                        pass  # headless / no display: print suffices

                # Double-migration corruption warning: the save loaded, but
                # its attributes were maxed out by the old bug and the world
                # will not play right (everyone ~99 overall). Warn loudly;
                # the user decides whether to keep playing, restore a
                # backup, or start fresh. The damage cannot be undone.
                if getattr(self, '_scale_corruption_detected', False):
                    _warn = (
                        "WARNING: this save's player attributes appear to "
                        "have been maxed out by an old save-migration bug "
                        f"({self._scale_corruption_detail}). "
                        "Everyone is ~99 overall and the damage cannot be "
                        "reversed. It is recommended to restore an older "
                        "backup of this save (from before its attributes "
                        "were maxed) or start a new game. "
                        "Loading it anyway will not corrupt anything further "
                        "-- the migration bug itself is fixed.")
                    print(_warn)
                    try:
                        messagebox.showwarning("Save May Be Corrupted", _warn)
                    except Exception:
                        pass

                # Re-sync mirrors. _restore_game_state rebuilds league teams
                # as NEW objects on the wrapped manager, so any other holder
                # of the old objects goes stale:
                #  - wrapper is the GUI app (SaveLoadView path): the inner
                #    GameManager keeps the pre-load user_team/current_date.
                #  - wrapper is the GameManager (direct path): a GUI app
                #    built on it keeps the pre-load mirrors. Without this,
                #    identity checks (game-day bundle lookup, schedule scans)
                #    compare against ghosts and the date desyncs.
                try:
                    _mgr = self.game_manager
                    _inner = getattr(_mgr, 'game_manager', None)
                    _true_gm = (_inner if (_inner is not None
                                           and _inner is not _mgr)
                                else _mgr)
                    if _true_gm is not _mgr:
                        for _attr in ('user_team', 'league', 'current_date'):
                            _v = getattr(_mgr, _attr, None)
                            if _v is not None or _attr == 'user_team':
                                try:
                                    setattr(_true_gm, _attr, _v)
                                except Exception:
                                    pass
                    _app = getattr(_true_gm, 'app', None)
                    if _app is not None and _app is not _mgr:
                        for _attr in ('league', 'user_team', 'current_date'):
                            _v = getattr(_true_gm, _attr, None)
                            if _v is not None or _attr == 'user_team':
                                try:
                                    setattr(_app, _attr, _v)
                                except Exception:
                                    pass
                except Exception as _se:
                    print(f"Mirror re-sync skipped (non-fatal): {_se}")

                # BUG-027: the waiver wire is app state, but a load swaps the
                # league objects -- rebuild the wire from the restored
                # players' on_waivers flags so a mid-waiver save/load can't
                # strand a player on the wire forever (never claimed,
                # never cleared). Mirrors the rehydration in the GUI
                # __init__ (headless load-then-build path).
                try:
                    _lg2 = getattr(self.game_manager, 'league', None)
                    if _lg2 is not None:
                        _wire = []
                        for _t in (getattr(_lg2, 'teams', None) or []):
                            # AI wire players sit on AHL list; scan all
                            for _attr in ('roster', 'ahl_roster', 'prospects'):
                                for _p in (getattr(_t, _attr, None) or []):
                                    if getattr(_p, 'on_waivers', False) and _p not in _wire:
                                        _wire.append(_p)
                        for _holder in (self.game_manager,
                                        getattr(self.game_manager, 'game_manager', None),
                                        getattr(self.game_manager, 'app', None)):
                            if _holder is None: continue
                            try:
                                _wl = getattr(_holder, 'waiver_list', None)
                                if isinstance(_wl, list): _wl[:] = _wire
                                else: _holder.waiver_list = list(_wire)
                            except Exception: pass
                except Exception as _wle:
                    print(f"waiver wire rehydration skipped (non-fatal): {_wle}")

                # Update UI if available
                if hasattr(self.game_manager, 'update_all_views'):
                    self.game_manager.update_all_views()

                return True
            else:
                _msg = ("Failed to restore game state"
                        + (": " + "; ".join(self._last_load_warnings[:5])
                           if self._last_load_warnings else "")
                        + (" (no pre-load state to roll back to)"
                           if _pre_load is None else ""))
                self._last_load_error = _msg
                print(_msg); logger.error(_msg)
                try:
                    None if quiet else messagebox.showerror("Load Error", _msg)
                except Exception:
                    pass
                return False
            
        except Exception as e:
            print(f"Error loading game: {e}")
            None if quiet else messagebox.showerror("Load Error", f"Failed to load game: {str(e)}")
            return False
    
    def _note_restore_warning(self, msg):
        """Record a partial-restore warning: printed, logged, and
        surfaced to the user by load_game (never silent)."""
        print(msg)
        logger.warning(msg)
        if not hasattr(self, '_restore_warnings'):
            self._restore_warnings = []
        self._restore_warnings.append(str(msg))

    def _restore_game_state(self, save_data: Dict[str, Any]) -> bool:
        """Restore the complete game state from save data"""
        self._restore_warnings = []
        # Career RNG (rng_state.py): seed load-time repair/backfill
        # draws deterministically (saved seed, or one derived from the
        # save's own content for pre-rng saves), then -- at the end of
        # restore -- put the stream back at the exact position it had
        # when the save was written. Save/load therefore does not
        # perturb the trajectory: save -> load -> advance equals
        # advance without saving, in any process.
        self._pending_rng_state = None
        try:
            import rng_state as _rng_state
            _seed = save_data.get('rng_seed') \
                if isinstance(save_data, dict) else None
            if _seed is None:
                _seed = _rng_state.derive_seed_from_save(save_data)
            _gm_rng = getattr(self.game_manager, 'game_manager',
                              self.game_manager)
            _gm_rng.rng_seed = _rng_state.seed_global(_seed)
            if isinstance(save_data, dict):
                self._pending_rng_state = save_data.get('rng_state')
        except Exception:
            pass
        try:
            # Check save version compatibility
            version = save_data.get('version', '1.0')
            if not self._is_compatible_version(version):
                messagebox.showwarning("Version Warning",
                                     f"Save file version {version} may not be fully compatible")
            # Legacy migration: saves before 2.0 used 1-50 attribute scale;
            # 2.0+ uses native 1-100. Scale old attributes up on load.
            # should_migrate_50_to_100() treats the attribute_scale stamp as
            # authoritative so contradictory saves (version 1.0 + scale 100)
            # are never migrated -- that was the double-migration corruption.
            self._migrate_50_to_100 = should_migrate_50_to_100(save_data)
            if self._migrate_50_to_100:
                print(f"Migrating save v{version} attributes from 1-50 to 1-100 scale")
            
            # Restore basic game state
            if 'current_date' in save_data and save_data['current_date']:
                self.game_manager.current_date = datetime.fromisoformat(save_data['current_date']).date()
            
            # Restore league. Structural loss (no league, no teams, or
            # fewer teams restored than serialized) must surface as a
            # failed load, not a silently half-empty world. Minor issues
            # (a dropped player, missing optional keys in old saves) only
            # log. The rest of the restore still runs so partial state is
            # as complete as possible, but the return value says False.
            _structural_failure = False
            _league_data = save_data.get('league') \
                if isinstance(save_data, dict) else None
            if not isinstance(_league_data, dict) or not _league_data:
                _structural_failure = True
                self._note_restore_warning(
                    "ERROR: save data has no league; this is not a "
                    "loadable game state")
            elif self._restore_league(_league_data) is False:
                _structural_failure = True
                self._note_restore_warning(
                    "ERROR: league restore failed or lost teams; "
                    "reporting load failure instead of continuing "
                    "with a partial league")

            # R5 (UI repairs, expanded): old saves were generated before
            # the full 24-role staff template existed -- backfill every
            # club's staff and the free-agent staff pool additively so old
            # saves load with complete, hireable staffs. Never raises.
            try:
                from database_generator import backfill_team_staff
                _league = getattr(self.game_manager, 'league', None)
                if _league is not None:
                    backfill_team_staff(_league)
            except Exception as _bse:
                print(f"staff backfill skipped (non-fatal): {_bse}")

            # AI board confidence + staff chairs: stamp saved
            # GMJobSecurity on teams (adopted at first board review)
            # and dedupe duplicate HC/GM chairs accumulated by AI
            # clean-house hires (lane A: 14 clubs with 2-3 NHL head
            # coaches after 2 seasons). Extras go to the FA staff
            # pool, nobody is deleted. Never fatal.
            try:
                _league = getattr(self.game_manager, 'league', None)
                if _league is not None:
                    self._restore_gm_security(_league, _league_data)
                    from people_systems import dedupe_staff_chairs
                    _pool = getattr(_league, 'free_agent_staff', None)
                    if not isinstance(_pool, list):
                        _league.free_agent_staff = _pool = []
                    for _team in getattr(_league, 'teams', None) or []:
                        _pool.extend(dedupe_staff_chairs(_team))
            except Exception as _cse:
                print(f"board/chair restore skipped (non-fatal): {_cse}")
            
            # Restore user team. Fail closed: clear any stale club
            # first (a Boston load must never land on the previous
            # Toronto career because the name lookup silently
            # no-opped), and a named-but-unrestorable user team is a
            # structural load failure (rollback), not a wrong-team
            # landing.
            _saved_user_team = save_data.get('user_team')
            try:
                self.game_manager.user_team = None
            except Exception:
                pass
            if _saved_user_team:
                if not self._restore_user_team(_saved_user_team):
                    _structural_failure = True
                    self._note_restore_warning(
                        f"ERROR: save's user team {_saved_user_team!r} "
                        "is not in the restored league; refusing to "
                        "land on a different club")
            
            # Restore schedule
            if 'schedule' in save_data:
                self._restore_schedule(save_data['schedule'])
            
            # Restore game results. Serialized results may carry team
            # refs ({"__team_ref__": name}) or decoded Team copies;
            # re-link home/away/winner to the LIVE league teams so
            # identity checks (calendar user results, winner == user)
            # work after a load.
            if 'game_results' in save_data:
                _results = save_data['game_results'] or []
                try:
                    _teams_by_name = {
                        getattr(t, 'team_name', None): t
                        for t in (getattr(
                            getattr(self.game_manager, 'league', None),
                            'teams', None) or [])}
                    _players_by_id = {}
                    _lg = getattr(self.game_manager, 'league', None)
                    for _t in (getattr(_lg, 'teams', None) or []):
                        for _b in ('roster', 'ahl_roster', 'prospects'):
                            for _p in (getattr(_t, _b, None) or []):
                                _players_by_id.setdefault(
                                    getattr(_p, 'id', None), _p)
                    for _pool in ('free_agents', 'draft_prospects',
                                  'undrafted_pool', 'draft_reentries'):
                        for _p in (getattr(_lg, _pool, None) or []):
                            _players_by_id.setdefault(
                                getattr(_p, 'id', None), _p)
                    for _r in _results:
                        if not isinstance(_r, dict):
                            continue
                        _gs = _r.get('game_stats')
                        if isinstance(_gs, dict):
                            for _row in _gs.values():
                                if not isinstance(_row, dict):
                                    continue
                                _pv = _row.get('player')
                                if isinstance(_pv, dict) and \
                                        '__player_ref__' in _pv:
                                    _live = _players_by_id.get(
                                        _pv['__player_ref__'])
                                    if _live is not None:
                                        _row['player'] = _live
                        for _k in ('home_team', 'away_team', 'winner',
                                   'loser'):
                            _v = _r.get(_k)
                            _name = None
                            if isinstance(_v, dict):
                                _name = _v.get('__team_ref__')
                            elif _v is not None:
                                _name = getattr(_v, 'team_name', None)
                            if _name in _teams_by_name:
                                _r[_k] = _teams_by_name[_name]
                except Exception:
                    pass
                self.game_manager.game_results = _results
            
            # Restore other game data
            # Live trade negotiations come back as dataclasses, not dicts
            # Always restore (missing/empty clears): the gm object is
            # reused across loads, so a conditional restore leaked the
            # previous career's pending offers into this one.
            if True:
                try:
                    import trade_negotiation as _tn
                    _tn.load_state(self, save_data.get(
                        'trade_negotiations') or [])
                except Exception as _tne:
                    print(f"trade negotiations restore failed (non-fatal): {_tne}")

            # Deadline-day game clock
            if 'deadline_clock' in save_data:
                try:
                    dc = save_data['deadline_clock'] or {}
                    self.game_manager.deadline_clock = dict(dc)
                except Exception as _dce:
                    print(f"deadline clock restore failed (non-fatal): {_dce}")

            # Coaching carousel (module 03): old saves lack the key and
            # come back with an empty carousel. Always restore (even when
            # the key is missing) so a previously loaded game's carousel
            # can never leak into this one.
            self._restore_coach_carousel(save_data.get('coach_carousel', []))

            # League Memory: season archive + Hall of Fame
            if 'league_history' in save_data:
                try:
                    from league_history import LeagueHistory
                    lh_data = save_data['league_history'] or {}
                    if lh_data:
                        _lh = LeagueHistory.from_dict(lh_data)
                    else:
                        _lh = LeagueHistory()
                    self.game_manager.league_history = _lh
                    try:
                        _app_lh = getattr(self.game_manager, 'app', None)
                        if _app_lh is not None:
                            _app_lh.league_history = _lh
                    except Exception:
                        pass
                    try:
                        self.game_manager.league.league_history = _lh
                    except Exception:
                        pass
                except Exception as _lhe:
                    print(f"league history restore failed (non-fatal): {_lhe}")
                    self.game_manager.league_history = None

            # Narrative ledger: rivalry + series memory (old saves backfill
            # empty — history is never invented, per the integrity rules).
            # Restored onto every owner: the wrapped manager, the GUI app
            # (the live ledger during play), and the module-global active
            # ledger -- otherwise the app kept reading its own stale object.
            if 'narrative_ledger' in save_data:
                try:
                    from narrative_ledger import NarrativeLedger
                    nl_data = save_data['narrative_ledger'] or {}
                    if nl_data:
                        restored = NarrativeLedger.from_dict(nl_data)
                    else:
                        restored = NarrativeLedger()
                    self._restore_canonical_ledger(restored)
                except Exception as _nle:
                    print(f"narrative ledger restore failed (non-fatal): {_nle}")
                    try:
                        self._restore_canonical_ledger(NarrativeLedger())
                    except Exception:
                        pass

            # Shot charts: replayable evidence
            if 'shot_charts' in save_data:
                try:
                    from shot_charts import ShotChartStore
                    sc_data = save_data['shot_charts'] or {}
                    if sc_data:
                        self.game_manager.shot_chart_store = ShotChartStore.from_dict(sc_data)
                    else:
                        self.game_manager.shot_chart_store = ShotChartStore()
                except Exception as _sce:
                    print(f"shot charts restore failed (non-fatal): {_sce}")
                    self.game_manager.shot_chart_store = None

            for key in ['player_stats_history', 'team_stats_history', 'draft_classes',
                       'scouting_reports', 'scout_region_assignments', 'waiver_claims', 'trade_history',
                       'contract_negotiations', 'inbox_messages', 'news_stories',
                       'training_programs', '_fantasy_draft_captaincy_deferred',
                       'recently_viewed_players', 'media_storylines']:
                if key not in save_data:
                    # Pending-offer state must not leak from the
                    # previously loaded career (gm is reused).
                    if key in ('waiver_claims', 'contract_negotiations'):
                        try:
                            setattr(self.game_manager, key,
                                    [] if key == 'waiver_claims' else {})
                        except Exception:
                            pass
                    continue
                if key == 'scouting_reports':
                    # Reports live on user_team (all live writes go there); the
                    # serialized form stores ids, re-linked against the restored
                    # league. Never restore onto game_manager (dead dict).
                    self._restore_scouting_reports(save_data[key])
                elif key == 'media_storylines':
                    # Storylines live on media_system; restored as MediaStoryline
                    # objects. Old saves lack the key -> empty list.
                    self._restore_media_storylines(save_data[key])
                else:
                    setattr(self.game_manager, key, save_data[key])

            # Fantasy draft pending flag (BUG-2 fix): restored onto the
            # wrapper and the inner GameManager alike -- readers live on
            # both (the day-advance blocker reads the inner manager, the
            # fantasy view reads the wrapper's game_manager).
            if 'pending_fantasy_draft' in save_data:
                _pfd = bool(save_data['pending_fantasy_draft'])
                for _t in (self.game_manager,
                           getattr(self.game_manager, 'game_manager', None)):
                    if _t is None:
                        continue
                    try:
                        _t.pending_fantasy_draft = _pfd
                    except Exception:
                        pass

            # Parked team-talk sessions (gating): restore Tier-B state so
            # a mid-talk save/load resumes honestly instead of losing the
            # talk. Sessions for other dates are stale (their game is
            # gone) and are dropped.
            if 'pending_sessions' in save_data:
                try:
                    self._restore_team_talk_sessions(
                        save_data.get('pending_sessions') or {})
                except Exception as _tte:
                    print(f"team-talk session restore failed (non-fatal): {_tte}")

            # World detail (lane D prompt 4): restore the per-league
            # detail choice; normalize so legacy 'scores' reads as the
            # 'quick' it always ran. Old saves: keep engine defaults.
            if 'sim_detail' in save_data:
                try:
                    from sim_detail_levels import normalize_detail
                    self.game_manager.sim_detail = normalize_detail(
                        save_data.get('sim_detail'))
                except Exception:
                    self.game_manager.sim_detail = dict(
                        save_data.get('sim_detail') or {})
            if save_data.get('user_league'):
                self.game_manager.user_league = save_data['user_league']

            # Re-mirror restored training programs into the Development
            # Center's module registry so the window shows them. REPLACE,
            # never merge: the registry is process-global, so merging
            # leaked the previous game's programs (keyed by player IDs
            # that may now be different people) into every later load,
            # including old saves with no programs at all.
            if 'training_programs' not in save_data:
                self.game_manager.training_programs = {}
            try:
                _programs = getattr(
                    self.game_manager, 'training_programs', None) or {}
                if not isinstance(_programs, dict):
                    logger.warning(
                        "training_programs in save is %r, not a dict; "
                        "clearing registry", type(_programs).__name__)
                    _programs = {}
                    self.game_manager.training_programs = {}
                _eps = sys.modules.get('enhanced_practice_system')
                if _eps is None and _programs:
                    import enhanced_practice_system as _eps
                if _eps is not None:
                    _registry = _eps.ACTIVE_TRAINING_PROGRAMS
                    _registry.clear()
                    _registry.update(_programs)
            except Exception as _tpe:
                print(f"training program registry restore failed: {_tpe}")
                logger.exception(
                    "training program registry restore failed")

            # Restore FM-style career state
            if save_data.get('career_data'):
                try:
                    from manager_career import CareerState
                    target = self.game_manager
                    # Career state lives on the GameManager, but the save
                    # manager may wrap the GUI app (SaveLoadView path) whose
                    # `career` is a read-only property — assigning to it
                    # raises AttributeError and silently drops the career.
                    # Unwrap to the inner GameManager first.
                    inner = getattr(target, 'game_manager', None)
                    if inner is not None and inner is not target:
                        target = inner
                    target.career = CareerState.from_dict(save_data['career_data'])
                except Exception as e:
                    self._note_restore_warning(
                        f"career data could not be restored: {e}")
            
            # Restore free agents
            if 'free_agents' in save_data:
                self._restore_free_agents(save_data['free_agents'])

            # D41 Phase 1: backfill scout tiers on old-save FAs that lack them.
            try:
                from scout_tiering import backfill_tiers as _bt
                _ut = getattr(self.game_manager, 'user_team', None)
                _lg = getattr(self.game_manager, 'league', None)
                if _lg is not None:
                    _bt(_lg, _ut)
            except Exception:
                pass

            # Fantasy-draft FA identity (BUG-2 fix): the draft pool
            # includes free agents, and the mid-draft journal restores
            # them as its own live objects (see from_state_dict). The
            # top-level FA list above restored them a SECOND time. Repoint
            # every FA entry at the draft's live object by id so there is
            # exactly one live object per player -- otherwise the same
            # man exists twice and picks/dedup audits corrupt.
            try:
                self._reconcile_fantasy_free_agents()
            except Exception as _e:
                print(f"fantasy FA reconcile failed (non-fatal): {_e}")

            # One-time migration: saves written before the 1-100 scale audit
            # store player attributes on the legacy ~50 scale. Detect by
            # league-wide attribute mean (legacy ~35, current ~72) and double
            # the 100-scale fields. Saves stamped attribute_scale >= 100
            # (i.e. written by the current engine) are never touched — the
            # mean heuristic misfires on modern prospect pools.
            try:
                self._migrate_legacy_attribute_scale(
                    save_data.get('attribute_scale'))
            except Exception as e:
                print(f"Legacy scale migration skipped: {e}")

            # Corruption check: saves already maxed by the old
            # double-migration bug are flagged here; load_game() warns.
            # The damage can't be undone (information is lost), so we
            # detect and warn rather than silently loading a broken world.
            try:
                self._detect_scale_corruption()
            except Exception as e:
                print(f"Scale-corruption check skipped: {e}")

            # Restore settings
            if 'settings' in save_data:
                self._restore_settings(save_data['settings'])

            # League rules (GM difficulty / fog / cap toggle): restamp
            # from the save, never inherit the previous career's.
            # Old saves carry no block -> Normal/fog-on defaults,
            # stamped explicitly so a prior Easy/fog-off career in
            # this process cannot leak in.
            try:
                _rules = save_data.get('league_rules') or {}
                import gm_difficulty as _gmd_l
                _diff_l = _gmd_l.normalize(
                    _rules.get('gm_difficulty', 'Normal'))
                _fog_l = bool(_rules.get('fog_of_war', True))
                _cap_l = bool(_rules.get('salary_cap_enabled', True))
                _league_l = getattr(self.game_manager, 'league', None)
                if _league_l is not None:
                    _gmd_l.stamp(_league_l, _diff_l)
                for _holder in (self.game_manager,
                                getattr(self.game_manager,
                                        'game_manager', None)):
                    if _holder is None:
                        continue
                    try:
                        _holder.gm_difficulty = _diff_l
                        _holder.fog_of_war = _fog_l
                        _holder.salary_cap_enabled = _cap_l
                        _ss_l = getattr(_holder, 'startup_settings',
                                        None)
                        if not isinstance(_ss_l, dict):
                            _ss_l = {}
                            _holder.startup_settings = _ss_l
                        _ss_l['gm_difficulty'] = _diff_l
                        _ss_l['fog_of_war'] = _fog_l
                        _ss_l['salary_cap'] = _cap_l
                    except Exception:
                        pass
                try:
                    import scouting_profiles as _sp_l
                    _sp_l.FOG_OF_WAR_OVERRIDE = _fog_l
                except Exception:
                    pass
            except Exception as _rle:
                self._note_restore_warning(
                    f"league rules restore failed: {_rle}")

            # Player IDs were restored verbatim, but the process-global
            # ID counter kept counting from wherever this process left
            # off -- new players (draft class, generated FAs) could be
            # handed an ID that a restored player already owns. Reseed
            # above every restored ID (league + free agents, hence here
            # at the end; _restore_league also reseeds for direct calls).
            self._reseed_player_id_counter()

            # Long-career self-repair + history backfill: verify totals/
            # statuses/contract counts, repair provable corruption with
            # a logged report (save_repair), then fold the repaired
            # state into the history engine (records/landmarks/retired
            # numbers/award history/milestone beats). Both passes are
            # idempotent and never fatal to the load; old saves gain a
            # history book built only from their own numbers.
            if not _structural_failure:
                try:
                    _league = getattr(self.game_manager, 'league', None)
                    if _league is not None:
                        from save_repair import (repair_summary,
                                                 verify_and_repair)
                        _report = verify_and_repair(
                            _league, game_manager=self.game_manager)
                        self._last_repair_report = _report
                        if _report.get('repair_count') or \
                                _report.get('warning_count'):
                            print(repair_summary(_report))
                        if _report.get('warning_count'):
                            self._note_restore_warning(
                                f"save self-repair left "
                                f"{_report['warning_count']} warning(s) "
                                f"unresolved (see repair summary above)")
                        import history_engine as _he
                        _league.history_engine = _he.from_dict(
                            getattr(_league, 'history_engine', None))
                        _he.rebuild_from_league(
                            _league.history_engine, _league,
                            getattr(self.game_manager,
                                    'league_history', None))
                except Exception as _hre:
                    print(f"self-repair/history backfill skipped "
                          f"(non-fatal): {_hre}")

            # AI decision cadence (weekly gate): restore the game-date
            # of the last pass so load doesn't run an extra pass.
            try:
                _ldd_raw = save_data.get('ai_last_decision_date') \
                    if isinstance(save_data, dict) else None
                _gm_ldd = getattr(self.game_manager, 'game_manager',
                                  self.game_manager)
                if _ldd_raw:
                    _ldd = datetime.fromisoformat(
                        str(_ldd_raw)).date()
                    _gm_ldd._ai_last_decision_date = _ldd
                    _ai_mgr = getattr(_gm_ldd, '_ai_manager', None)
                    if _ai_mgr is not None:
                        _ai_mgr.last_decision_date = _ldd
            except Exception:
                pass
            # Rebind pending UFA considerations now that teams and
            # free agents exist (plain rows stashed in _restore_league).
            try:
                _lg_ufa = getattr(self.game_manager, 'league', None)
                _raw_ufa = getattr(_lg_ufa, '_ufa_considerations_raw',
                                   None)
                if _lg_ufa is not None:
                    # Always restore, even when empty: restore clears
                    # the map first, so a save with no pending UFA
                    # offers cannot inherit the previous career's
                    # considerations (league object is reused).
                    from ufa_consideration import restore_considerations
                    restore_considerations(_lg_ufa, _raw_ufa or [])
                if _lg_ufa is not None and hasattr(
                        _lg_ufa, '_ufa_considerations_raw'):
                    del _lg_ufa._ufa_considerations_raw
            except Exception:
                pass
            # Restore the exact career-stream position from save time
            # (see top of _restore_game_state). Old saves have none:
            # the deterministic load seed above is their stream.
            try:
                import rng_state as _rng_state
                if getattr(self, '_pending_rng_state', None):
                    _rng_state.restore_global_state(
                        self._pending_rng_state)
                self._pending_rng_state = None
            except Exception:
                pass
            return not _structural_failure

        except Exception as e:
            print(f"Error restoring game state: {e}")
            logger.exception("Error restoring game state")
            return False

    def _reseed_player_id_counter(self) -> None:
        """Advance game_classes.player_id_counter above all restored IDs.

        Player.id's default_factory is ``lambda: next(player_id_counter)``
        resolved against the game_classes module global at call time, so
        replacing that module attribute reseeds every future Player.
        The counter is never rewound: if this process already handed out higher IDs (objects
        outside the restored league may still hold them), keep going
        from there. Burns at most one ID to peek at the current value
        (itertools.count has no peek).
        """
        try:
            import game_classes as _gc

            max_id = None

            def _scan(players):
                nonlocal max_id
                for p in players or []:
                    pid = getattr(p, 'id', None)
                    if isinstance(pid, int) and not isinstance(pid, bool):
                        if max_id is None or pid > max_id:
                            max_id = pid

            gm = self.game_manager
            league = getattr(gm, 'league', None)
            if league is not None:
                for team in getattr(league, 'teams', None) or []:
                    _scan(getattr(team, 'roster', None))
                    _scan(getattr(team, 'ahl_roster', None))
                    _scan(getattr(team, 'prospects', None))
                _scan(getattr(league, 'draft_prospects', None))
                _scan(getattr(league, 'undrafted_pool', None))
                _scan(getattr(league, 'draft_reentries', None))
                _scan(getattr(league, 'free_agents', None))
            _scan(getattr(gm, 'free_agents', None))
            _dbm = getattr(gm, 'database_manager', None)
            if _dbm is not None:
                _scan(getattr(_dbm, 'free_agents', None))

            if max_id is None:
                return
            current = next(_gc.player_id_counter)
            start = max(max_id + 1, current + 1)
            _gc.player_id_counter = itertools.count(start)
            logger.debug(
                "player_id_counter reseeded to %d (max restored id %d)",
                start, max_id)
        except Exception as e:
            # Loud, not fatal: the load itself succeeded, but ID
            # collisions are now possible and must not pass silently.
            print(f"WARNING: could not reseed player ID counter: {e}")
            logger.exception("could not reseed player ID counter")
    
    def _restore_league(self, league_data: Dict[str, Any]) -> bool:
        """Restore league data. Returns False on structural loss.

        Structural = league_data not a dict, teams missing/not a list/
        empty, fewer teams restored than serialized, or an unexpected
        exception. Optional-key gaps in old saves and individual dropped
        players are NOT structural: they log and the load proceeds.
        Callers that ignore the return value keep the old behavior.
        """
        if not isinstance(league_data, dict) or not league_data:
            msg = "ERROR: league data missing or not a dict; cannot restore"
            print(msg)
            logger.error(msg)
            return False
        try:
            from game_classes import League, Team
            
            # Create or update league
            if not hasattr(self.game_manager, 'league') or not self.game_manager.league:
                self.game_manager.league = League(
                    league_name=league_data.get('league_name', 'NHL'),
                    season_year=league_data.get('season_year', 2024)
                )
            
            league = self.game_manager.league
            league.league_name = league_data.get('league_name', 'NHL')
            league.season_year = league_data.get('season_year', 2024)
            # BUG-018: re-anchor the draft-pick value/expiry clock to the
            # save's upcoming draft (season_year+1 -- the save's season
            # draft was already held). The anchor is process-global, set
            # only at league creation and end_of_season -- without this,
            # every loaded career values picks against the real-world
            # year and BUG-016's expired-pick guards silently don't apply.
            try:
                from game_classes import set_pick_value_anchor_year
                set_pick_value_anchor_year(int(league.season_year) + 1)
            except Exception:
                pass
            league.standings = _copy.deepcopy(league_data.get('standings', {}) or {})
            # Waiver priority state (see _serialize_league). Old
            # saves lack the keys -> empty demotion / no basis, as
            # before.
            league._waiver_claim_demotion = [
                str(n) for n in
                (league_data.get('waiver_claim_demotion', None) or [])
                if isinstance(n, str)]
            league._waiver_priority_basis_key = league_data.get(
                'waiver_priority_basis_key', None)
            league.previous_season_standings = _copy.deepcopy(
                league_data.get('previous_season_standings', None) or {})
            league.previous_season_label = str(
                league_data.get('previous_season_label', '') or '')
            league.host_rulings = [dict(r) for r in
                                   (league_data.get('host_rulings', None)
                                    or []) if isinstance(r, dict)]
            league.schedule_generated = league_data.get('schedule_generated', False)
            # BUG-001 fix (2026-10-03): restore season_games_count; old saves
            # without it fall back to 82 (their original season length).
            league.season_games_count = league_data.get('season_games_count', 82)
            league.playoff_format = league_data.get('playoff_format', 'divisional')
            # Scoring Rate: old saves default 100%; stamp the active
            # mirror so every engine (incl. call sites without league=)
            # and MP clients use the host/save value.
            try:
                from scoring_balance import (normalize_scoring_rate,
                                             set_active_scoring_rate)
                league.scoring_rate = normalize_scoring_rate(
                    league_data.get('scoring_rate', 1.0))
                set_active_scoring_rate(league.scoring_rate)
                if self.game_manager is not None:
                    self.game_manager.scoring_rate = league.scoring_rate
            except Exception:
                league.scoring_rate = 1.0
            league.outdoor_history = list(league_data.get('outdoor_history', []) or [])
            league.all_star_rosters = {str(k): dict(v) for k, v in
                                       (league_data.get('all_star_rosters', None) or {}).items()}
            league.rivalries = [dict(r) for r in
                                (league_data.get('rivalries', None) or [])]
            league.vezina_votes = {str(k): dict(v) for k, v in
                                   (league_data.get('vezina_votes', None) or {}).items()}
            league.cup_recap_sent = league_data.get('cup_recap_sent', None)
            try:
                league.awards_processed_seasons = sorted(
                    int(y) for y in
                    (league_data.get('awards_processed_seasons', None)
                     or []))
            except Exception:
                league.awards_processed_seasons = []
            # AI trade market: plain dicts; missing = old save -> lazy init.
            try:
                _tm = league_data.get('trade_market', None)
                league.trade_market = _copy.deepcopy(_tm) if isinstance(_tm, dict) else None
                _rev = league_data.get('revolutionary_state', None)
                league.revolutionary_state = _copy.deepcopy(_rev) if isinstance(_rev, dict) else None
                league.trade_blocks = {str(k): list(v) for k, v in
                                       (league_data.get('trade_blocks', None) or {}).items()}
                # Rebound after free agents restore (end of
                # _restore_game_state); stash the plain rows here.
                league._ufa_considerations_raw = league_data.get(
                    'ufa_considerations', None)
            except Exception:
                league.trade_market = None
                league.trade_blocks = {}
            league.ceremony_schedule = [dict(c) for c in
                                        (league_data.get('ceremony_schedule', None)
                                         or [])]
            # Immortality restores: retired-player snapshots (HOF ballot
            # arcs) and the milestone idempotency set. Absent in old
            # saves -> empty, same as a fresh league.
            league.retired_players = [dict(r) for r in
                                      (league_data.get('retired_players', None) or [])]
            # History engine + repair log (plain data; corrupt entries
            # are dropped by history_engine.from_dict at the load hook,
            # never fatal). Absent in old saves -> rebuilt below.
            league.history_engine = _copy.deepcopy(
                league_data.get('history_engine', None) or {})
            league.repair_log = _copy.deepcopy(
                league_data.get('repair_log', None) or [])
            try:
                league._milestone_celebrated = set(
                    tuple(k) for k in
                    (league_data.get('_milestone_celebrated', None) or []))
            except Exception:
                league._milestone_celebrated = set()
            # Bucket 4: carryover-chase idempotency. Absent in old
            # saves -> empty, same as a fresh league.
            try:
                league._milestone_carryover_noted = set(
                    league_data.get('_milestone_carryover_noted', None) or [])
            except Exception:
                league._milestone_carryover_noted = set()
            # Draft-steal retrospective idempotency. Absent in old
            # saves -> empty, same as a fresh league.
            try:
                league.steal_retro_posted = set(
                    league_data.get('steal_retro_posted', None) or [])
            except Exception:
                league.steal_retro_posted = set()
            # Copycat-league dynasty tracking. Absent in old saves ->
            # no defending champ, no dynasty runs -- same as fresh.
            league._last_cup_champ = league_data.get('_last_cup_champ', None)
            try:
                league._last_champ_core = frozenset(
                    league_data.get('_last_champ_core', None) or [])
            except Exception:
                league._last_champ_core = frozenset()
            try:
                league._blueprint_dynasties = dict(
                    league_data.get('_blueprint_dynasties', None) or {})
            except Exception:
                league._blueprint_dynasties = {}
            # Media story state: rebuild Narrative / CoachMediaBeef
            # objects from their plain-dict snapshots; fines are
            # already dicts. Absent in old saves -> no active stories.
            try:
                from media_engine import Narrative, CoachMediaBeef
                _narrs = []
                for _nd in (league_data.get('media_narratives', None) or []):
                    try:
                        _n = Narrative.__new__(Narrative)
                        _n.__dict__.update(dict(_nd))
                        _narrs.append(_n)
                    except Exception:
                        continue
                league.media_narratives = _narrs
                _beefs = []
                for _bd in (league_data.get('coach_media_beefs', None) or []):
                    try:
                        _b = CoachMediaBeef.__new__(CoachMediaBeef)
                        _b.__dict__.update(dict(_bd))
                        _beefs.append(_b)
                    except Exception:
                        continue
                league.coach_media_beefs = _beefs
            except Exception:
                league.media_narratives = []
                league.coach_media_beefs = []
            league.media_fines = [dict(f) for f in
                                  (league_data.get('media_fines', None) or [])]
            league.draft_day_deals = list(
                league_data.get('draft_day_deals', None) or [])
            try:
                league.lottery_results = {
                    int(k): [dict(r) for r in v]
                    for k, v in (league_data.get('lottery_results', None) or {}).items()
                }
            except Exception:
                league.lottery_results = {}
            league.lottery_held_years = sorted(
                league_data.get('lottery_held_years', None) or [])
            try:
                league.intl_held = {
                    str(k): sorted(v) for k, v in
                    (league_data.get('intl_held', None) or {}).items()
                }
                if "olympics" not in league.intl_held:
                    league.intl_held["olympics"] = []
                if "worlds" not in league.intl_held:
                    league.intl_held["worlds"] = []
            except Exception:
                league.intl_held = {"olympics": [], "worlds": []}
            league.intl_history = [dict(h) for h in
                                   (league_data.get('intl_history', None) or [])]
            try:
                league.intl_prep = {
                    int(k): v for k, v in
                    (league_data.get('intl_prep', None) or {}).items()
                }
            except Exception:
                league.intl_prep = {}
            league.intl_announced = sorted(
                league_data.get('intl_announced', None) or [])
            # Tentpole event state (years the entry draft was held, event
            # prompts already shown). Defaults keep old saves working.
            league.draft_held_years = list(league_data.get('draft_held_years', []) or [])
            # Years the draft's picks were actually conducted (idempotency
            # guard for the headless conductor / war room). Old saves lack
            # the key -> empty list (nothing was stamped yet).
            league.draft_conducted_years = sorted(
                league_data.get('draft_conducted_years', None) or [])
            # Draft grades history {str(year): [(team, grade, ratio)]}.
            # Old saves lack the key -> empty dict.
            try:
                _dgh = league_data.get('draft_grades_history', None) or {}
                league.draft_grades_history = {
                    str(k): [(t, g, float(r)) for t, g, r in (v or [])]
                    for k, v in _dgh.items()}
            except Exception:
                league.draft_grades_history = {}
            try:
                _drh = league_data.get('draft_recap_history', None) or {}
                league.draft_recap_history = {
                    str(k): v for k, v in _drh.items()
                    if isinstance(v, dict)}
            except Exception:
                league.draft_recap_history = {}
            try:
                _dh = league_data.get('draft_history', None) or {}
                league.draft_history = {
                    str(k): [dict(r) for r in (v or [])]
                    for k, v in _dh.items()}
            except Exception:
                league.draft_history = {}
            try:
                import copy as _copy_dj
                league.decision_journal = [
                    _copy_dj.deepcopy(e) for e in
                    (league_data.get('decision_journal', None) or [])
                    if isinstance(e, dict)]
            except Exception:
                league.decision_journal = []
            try:
                _up = league_data.get('universe_pack', None)
                league.universe_pack = (
                    _copy_dj.deepcopy(_up) if isinstance(_up, dict)
                    else None)
            except Exception:
                league.universe_pack = None
            # Prospect awards news + prospect-class year stamp (his draft
            # wave). Old saves lack the keys -> empty news, None year (his
            # draft flow regenerates the class when the stamp mismatches).
            league.prospect_awards_news = list(
                league_data.get('prospect_awards_news', []) or [])
            # ELC slide headlines. Old saves lack the key -> empty news.
            league.elc_slide_news = list(
                league_data.get('elc_slide_news', []) or [])
            # Rivalry-review verdicts. Old saves lack the key -> empty news.
            league.rivalry_review_news = list(
                league_data.get('rivalry_review_news', []) or [])
            # Staff breakthrough headlines. Old saves lack the key ->
            # empty news.
            league.staff_breakthrough_news = list(
                league_data.get('staff_breakthrough_news', []) or [])
            league.draft_prospects_year = league_data.get('draft_prospects_year', None)
            # AHL league state (see serialize side). Old saves lack
            # the keys -> empty/None, ahl_schedule_active backfills.
            try:
                league.ahl_schedule = [
                    (str(g[0]), int(g[1]), int(g[2]))
                    for g in (league_data.get('ahl_schedule', None) or [])
                    if isinstance(g, (list, tuple)) and len(g) >= 3]
            except Exception:
                league.ahl_schedule = []
            league.ahl_schedule_season = league_data.get(
                'ahl_schedule_season', None)
            league.ahl_schedule_label = league_data.get(
                'ahl_schedule_label', None)
            try:
                league.ahl_standings = {
                    int(k): dict(v) for k, v in
                    (league_data.get('ahl_standings', None) or {}).items()
                    if isinstance(v, dict)}
            except Exception:
                league.ahl_standings = {}
            try:
                league.ahl_played = {
                    int(i) for i in
                    (league_data.get('ahl_played', None) or [])}
            except Exception:
                league.ahl_played = set()
            league.ahl_results = [
                dict(r) for r in
                (league_data.get('ahl_results', None) or [])
                if isinstance(r, dict)]
            try:
                import copy as _copy_ahl
                league.ahl_bracket = _copy_ahl.deepcopy(
                    league_data.get('ahl_bracket', None))
            except Exception:
                league.ahl_bracket = None
            league.ahl_champions = [
                dict(r) for r in
                (league_data.get('ahl_champions', None) or [])
                if isinstance(r, dict)]
            league.ahl_calder_done = league_data.get(
                'ahl_calder_done', None)
            for _gk, _gv in (league_data.get('league_guards', None)
                             or {}).items():
                try:
                    setattr(league, _gk, _gv)
                except Exception:
                    pass
            league._camp_scrimmage_dates = list(
                league_data.get('camp_scrimmage_dates', None) or [])
            league.preseason_predictions = dict(
                league_data.get('preseason_predictions', None) or {})
            league.previous_season_standings = dict(
                league_data.get('previous_season_standings', None) or {})
            league.media_recent_faces = list(
                league_data.get('media_recent_faces', None) or [])
            # Draft class + staff pools (see serialize side). Old saves lack
            # the keys -> empty lists (draft regenerates its class at draft
            # time when empty; staff stays empty for old saves).
            try:
                league.draft_prospects = [
                    p for p in (self._restore_player(d)
                                for d in (league_data.get('draft_prospects', None) or []))
                    if p is not None]
            except Exception:
                league.draft_prospects = []
            try:
                league.undrafted_pool = [
                    p for p in (self._restore_player(d)
                                for d in (league_data.get('undrafted_pool', None) or []))
                    if p is not None]
            except Exception:
                league.undrafted_pool = []
            try:
                league.draft_reentries = [
                    p for p in (self._restore_player(d)
                                for d in (league_data.get('draft_reentries', None) or []))
                    if p is not None]
            except Exception:
                league.draft_reentries = []
            try:
                league.free_agent_staff = [
                    s for s in (self._restore_staff(d)
                                for d in (league_data.get('free_agent_staff', None) or []))
                    if s is not None]
            except Exception:
                league.free_agent_staff = []
            # Staff pool backfill (Muck 2026-10-02): old saves have ~192
            # staff; top up to the new ~896 target so every position has
            # real options. Never raises; generation is bounded.
            try:
                _pool = getattr(league, "free_agent_staff", None) or []
                if len(_pool) < 840:
                    from database_generator import DatabaseGenerator as _DG
                    _gen = _DG.__new__(_DG)
                    _need = 896 - len(_pool)
                    _extra = _gen._generate_free_agent_staff(_need)
                    _ids = {getattr(s, "id", None) for s in _pool}
                    for _s in _extra:
                        if getattr(_s, "id", None) not in _ids:
                            _pool.append(_s)
                    league.free_agent_staff = _pool
            except Exception:
                pass
            try:
                league.overseas_staff = [
                    s for s in (self._restore_staff(d)
                                for d in (league_data.get('overseas_staff', None) or []))
                    if s is not None]
            except Exception:
                league.overseas_staff = []
            league.event_day_prompted = [
                list(p) for p in (league_data.get('event_day_prompted', []) or [])
            ]
            # Restore salary cap system. Old saves lack the key -> defaults
            # to the modern $104M cap with empty history (no crash, no data loss).
            try:
                from salary_cap_system import SalaryCapSystem
                league.salary_cap_system = SalaryCapSystem.from_dict(
                    league_data.get('salary_cap_system') or {})
                # Sync team caps to the restored league cap
                _restored_cap = league.salary_cap_system.current_cap
                for _t in league.teams:
                    # Old saves: NHL clubs carry the stale $104M
                    # default; the restored league cap is canonical.
                    if str(getattr(_t, 'league_name', '') or '') == \
                            'National Hockey League':
                        _t.salary_cap = _restored_cap
                    elif not getattr(_t, 'salary_cap', 0):
                        _t.salary_cap = _restored_cap
            except Exception:
                pass
            
            # Restore teams (clear existing and restore from save)
            league.teams.clear()
            teams_data = league_data.get('teams', [])
            if not isinstance(teams_data, list) or not teams_data:
                msg = ("ERROR: league data has no teams; refusing to "
                       "present an empty league as a successful load")
                print(msg)
                logger.error(msg)
                return False

            _dropped_teams = []
            for team_data in teams_data:
                team = self._restore_team(team_data)
                if team:
                    league.teams.append(team)
                else:
                    _dropped_teams.append(
                        (team_data or {}).get('team_name', '?')
                        if isinstance(team_data, dict) else '?')
            if _dropped_teams or len(league.teams) != len(teams_data):
                msg = (f"ERROR: team restore lost "
                       f"{len(teams_data) - len(league.teams)} of "
                       f"{len(teams_data)} teams: {_dropped_teams}")
                print(msg)
                logger.error(msg)
                # Still reseed: the partial league's players exist and
                # future IDs must not collide with them.
                self._reseed_player_id_counter()
                return False

            # Draft-pick uniqueness: one pick per (year, round,
            # original team) exists in the world, held by exactly one
            # club. Generation no longer resurrects traded picks
            # (Team.initialize_draft_picks is identity-keyed), but
            # pre-fix and edited/corrupt saves can still carry
            # duplicates, so restore dedupes -- by PROVENANCE, not
            # team order. First-holder-wins dropped the buyer's
            # legit traded copy whenever the seller preceded the
            # buyer in the teams list (44 of 82 in the seed-20261229
            # rollover save), silently reverting the pick to the
            # seller. Keeper ranking: a copy with trade provenance
            # (traded_from set / held away from its original club)
            # beats a clean own-club copy (the resurrected shape);
            # ties keep the first holder. Drops are reported with
            # count AND identities -- never silent.
            try:
                def _pf(_pick, _k, _d=None):
                    return (_pick.get(_k, _d)
                            if isinstance(_pick, dict)
                            else getattr(_pick, _k, _d))

                def _pick_rank(_holder, _pick):
                    # Trade provenance is strongest; then the copy
                    # whose stated owner is its holder (an edited
                    # copy planted on another club still names the
                    # original owner and loses); then held-away.
                    _orig = _pf(_pick, 'original_team')
                    return (1 if _pf(_pick, 'traded_from') else 0,
                            1 if _pf(_pick, 'current_team') == _holder
                            else 0,
                            1 if _holder != _orig else 0)

                # Pass 1: rank every copy (each list occurrence --
                # a shared object sitting in two clubs' lists is
                # two copies) and greedily accept best-first while
                # its identity and pick id are still unclaimed.
                _entries = []  # (rank, seq, holder, year_key, pick)
                _seq = 0
                for _t in league.teams:
                    _dp = getattr(_t, 'draft_picks', None)
                    if not isinstance(_dp, dict):
                        continue
                    for _yr, _rows in _dp.items():
                        for _pick in _rows or []:
                            _entries.append((
                                _pick_rank(_t.team_name, _pick), _seq,
                                _t.team_name, _yr, _pick))
                            _seq += 1
                _accepted = set()
                _claimed_idents, _claimed_ids = set(), set()
                for _rank, _seq, _holder, _yr, _pick in sorted(
                        _entries, key=lambda e: (e[0], -e[1]),
                        reverse=True):
                    _ident = (_pf(_pick, 'year', _yr),
                              _pf(_pick, 'round'),
                              _pf(_pick, 'original_team'))
                    _pid = _pf(_pick, 'id')
                    if _ident in _claimed_idents or (
                            _pid and _pid in _claimed_ids):
                        continue
                    _claimed_idents.add(_ident)
                    if _pid:
                        _claimed_ids.add(_pid)
                    _accepted.add(_seq)
                # Pass 2: drop every non-accepted copy, loudly.
                _dropped = []
                _seq = 0
                for _t in league.teams:
                    _dp = getattr(_t, 'draft_picks', None)
                    if not isinstance(_dp, dict):
                        continue
                    for _yr in list(_dp.keys()):
                        _keep = []
                        for _pick in _dp.get(_yr) or []:
                            _this_seq = _seq
                            _seq += 1
                            if _this_seq not in _accepted:
                                _ident = (_pf(_pick, 'year', _yr),
                                          _pf(_pick, 'round'),
                                          _pf(_pick, 'original_team'))
                                _dropped.append(
                                    f"{_ident[0]} R{_ident[1]} "
                                    f"{_ident[2]} (held by "
                                    f"{_t.team_name})")
                                continue
                            # Holder is truth for current owner.
                            try:
                                if isinstance(_pick, dict):
                                    _pick['current_team'] = _t.team_name
                                else:
                                    _pick.current_team = _t.team_name
                            except Exception:
                                pass
                            _keep.append(_pick)
                        _dp[_yr] = _keep
                if _dropped:
                    self._note_restore_warning(
                        f"dropped {len(_dropped)} duplicate draft "
                        f"pick(s) on restore (one pick per year/round/"
                        f"original team; traded copy kept over clean "
                        f"own-club copy): " + "; ".join(_dropped))
            except Exception as _dpe:
                print(f"draft-pick dedupe skipped: {_dpe}")

            # Restore a live playoff bracket (mid-tournament save). Teams
            # now exist again, so series can re-point at them by name.
            try:
                self._restore_playoff_bracket(
                    league, league_data.get('playoff_bracket'))
            except Exception:
                pass

            # Draft session journals (BUG-2 fix): restore AFTER teams (and
            # the draft class) exist, so pick logs re-resolve players by
            # id against the rebuilt rosters. A journal that can't be
            # honored sets an honest unavailable marker -- the matching
            # view then shows "draft unavailable" instead of silently
            # starting a fresh draft over committed picks.
            try:
                self._restore_entry_draft_session(
                    league, league_data.get('entry_draft_session'))
            except Exception as _e:
                print(f"entry draft session restore failed: {_e}")
                try:
                    league.entry_draft_session = None
                except Exception:
                    pass
                try:
                    league.entry_draft_unavailable_reason = (
                        "The saved draft session couldn't be restored "
                        f"({_e}). No new draft was started.")
                except Exception:
                    pass
            try:
                self._restore_fantasy_draft_session(
                    league, league_data.get('fantasy_draft_session'))
            except Exception as _e:
                print(f"fantasy draft session restore failed: {_e}")
                try:
                    league.fantasy_draft_manager = None
                except Exception:
                    pass
                try:
                    league.fantasy_draft_unavailable_reason = (
                        "The saved fantasy draft couldn't be restored "
                        f"({_e}). No new draft was started; your rosters "
                        "are untouched.")
                except Exception:
                    pass

            # Expansion migration: standings rows for every NHL club
            # (33/34 after mid-career expansion), AHL affiliate
            # re-linking, commissioner structure synced to the live
            # league, pending expansion kept for the rollover. Old
            # saves without expansion state migrate as a no-op.
            try:
                import expansion_live as _expansion
                _expansion.migrate_expansion_state(league)
            except Exception:
                pass

            # Restored player IDs must never be reissued (see
            # _reseed_player_id_counter). _restore_game_state reseeds
            # again after free agents; doing it here covers direct
            # _restore_league callers (MP snapshot paths, tests).
            self._reseed_player_id_counter()
            return True

        except Exception as e:
            print(f"Error restoring league: {e}")
            logger.exception("Error restoring league")
            return False

    def _serialize_playoff_bracket(self, league):
        """Serialize the live playoff bracket (plain dicts; None when idle)."""
        try:
            b = getattr(league, 'playoff_bracket', None)
            if b is None or not getattr(b, 'playoff_series', None):
                return None
            if not any(b.playoff_series.get(r)
                       for r in ('wild_card', 'division_semifinals',
                                 'division_finals', 'conference_finals',
                                 'stanley_cup_final')):
                return None
            champ = getattr(b, 'stanley_cup_champion', None)
            return {
                'current_round': getattr(b, 'current_round', 'wild_card'),
                'is_projection': bool(getattr(b, 'is_projection', False)),
                'champion': getattr(champ, 'team_name', None),
                'season_year': getattr(league, 'season_year', None),
                # Series-id counter: later rounds must mint fresh ids
                # after a restore, never reuse a completed round's.
                'series_seq': int(getattr(b, '_series_seq', 0) or 0),
                'eastern': [getattr(t, 'team_name', '')
                            for t in getattr(b, 'eastern_teams', None) or []],
                'western': [getattr(t, 'team_name', '')
                            for t in getattr(b, 'western_teams', None) or []],
                'series': [
                    {'round': rkey,
                     'round_name': getattr(s, 'round_name', ''),
                     'team1': getattr(s.team1, 'team_name', ''),
                     'team2': getattr(s.team2, 'team_name', ''),
                     't1_wins': int(getattr(s, 'team1_wins', 0) or 0),
                     't2_wins': int(getattr(s, 'team2_wins', 0) or 0),
                     'games_played': int(getattr(s, 'games_played', 0) or 0),
                     'is_complete': bool(getattr(s, 'is_complete', False)),
                     'winner': getattr(getattr(s, 'winner', None),
                                       'team_name', None),
                     'game_results': [dict(g) for g in
                                      getattr(s, 'game_results', None) or []],
                     # Dynamic scheduling state (None-safe for old saves).
                     'series_id': getattr(s, 'series_id', '') or '',
                     'bracket_side': getattr(s, 'bracket_side', '') or '',
                     'start_date': getattr(
                         getattr(s, 'start_date', None), 'isoformat',
                         lambda: None)(),
                     'end_date': getattr(
                         getattr(s, 'end_date', None), 'isoformat',
                         lambda: None)(),
                     'game_dates': [
                         d.isoformat() for d in
                         getattr(s, 'game_dates', None) or []
                         if hasattr(d, 'isoformat')],
                     # Hype state (None-safe for old saves).
                     'rivalry_heat': float(getattr(s, 'rivalry_heat',
                                                   0.0) or 0.0),
                     'hype_tags': list(getattr(s, 'hype_tags', None)
                                       or []),
                     'marquee': bool(getattr(s, 'marquee', False))}
                    for rkey, slist in b.playoff_series.items()
                    for s in slist or []
                ],
            }
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Draft session journals (BUG-2 fix, 2026-09-30). The live draft
    # sessions are league-owned objects; saves persist plain-dict
    # journals derived from them, and loads rebuild live sessions from
    # those journals -- after teams and the draft class exist, so pick
    # logs can re-resolve players by id. A journal that can't be honored
    # sets an honest unavailable marker, never a silent fresh draft.
    # ------------------------------------------------------------------
    def _serialize_entry_draft_session(self, league):
        """Plain-dict journal of the live entry-draft war-room session.

        A live session that FAILS to serialize returns an explicit error
        sentinel, not None: None means "no draft in progress" and would
        let a later load silently start a fresh draft over committed
        picks. The sentinel degrades the load to an honest unavailable
        state instead.
        """
        try:
            sess = getattr(league, 'entry_draft_session', None)
            if sess is None or bool(getattr(sess, 'completed', False)):
                return None
            to_dict = getattr(sess, 'to_dict', None)
            if not callable(to_dict):
                return None
            return to_dict()
        except Exception as e:
            print(f"entry draft session serialize failed (non-fatal): {e}")
            return {'__journal_error__': f"{type(e).__name__}: {e}"}

    def _serialize_fantasy_draft_session(self, league):
        """Plain-dict journal of the live fantasy draft manager.

        Same sentinel contract as the entry-draft journal above: a
        failed serialization must not masquerade as "no draft".
        """
        try:
            from fantasy_draft import FantasyDraftManager
            mgr = getattr(league, 'fantasy_draft_manager', None)
            if not isinstance(mgr, FantasyDraftManager):
                return None
            return mgr.to_state_dict(self._serialize_player)
        except Exception as e:
            print(f"fantasy draft session serialize failed (non-fatal): {e}")
            return {'__journal_error__': f"{type(e).__name__}: {e}"}

    def _restore_entry_draft_session(self, league, data):
        """Rebuild the league-owned entry-draft session from its journal."""
        # Clear any stale in-memory session first: a load must never leak
        # the pre-load draft into the rebuilt league.
        try:
            league.entry_draft_session = None
        except Exception:
            pass
        try:
            league.entry_draft_unavailable_reason = None
        except Exception:
            pass
        if not data:
            return
        # A damaged journal saved as a sentinel: honest unavailable, never
        # a silent fresh draft over committed picks.
        if isinstance(data, dict) and data.get('__journal_error__'):
            try:
                league.entry_draft_unavailable_reason = (
                    "The saved draft session journal was damaged "
                    f"({data.get('__journal_error__')}). No new draft was "
                    "started.")
            except Exception:
                pass
            return
        from draft_night import EntryDraftSession
        sess = EntryDraftSession.from_dict(data)
        # Revalidate against the rebuilt league now (fail fast, honest).
        # Audit findings are warnings, not corruption: the session still
        # resumes, and the war room surfaces them on re-entry.
        try:
            _issues = sess.audit(league)
        except Exception:
            _issues = []
        if _issues:
            print("entry draft session audit on load: "
                  + "; ".join(str(i) for i in _issues[:5]))
        league.entry_draft_session = sess

    def _restore_fantasy_draft_session(self, league, data):
        """Rebuild the league-owned fantasy draft manager from its journal."""
        try:
            league.fantasy_draft_manager = None
        except Exception:
            pass
        try:
            league.fantasy_draft_unavailable_reason = None
        except Exception:
            pass
        if not data:
            return
        # A damaged journal saved as a sentinel: honest unavailable, never
        # a silent fresh draft (which would wipe/redeal the player pool).
        if isinstance(data, dict) and data.get('__journal_error__'):
            try:
                league.fantasy_draft_unavailable_reason = (
                    "The saved fantasy draft journal was damaged "
                    f"({data.get('__journal_error__')}). No new draft was "
                    "started; your rosters are untouched.")
            except Exception:
                pass
            return
        from fantasy_draft import FantasyDraftManager
        mgr = FantasyDraftManager.from_state_dict(
            data, league, self._restore_player)
        league.fantasy_draft_manager = mgr

    def _reconcile_fantasy_free_agents(self):
        """Point restored FA entries at the fantasy draft's live objects.

        The mid-draft journal restores pool players (including free
        agents) as its own live objects; _restore_free_agents restored
        the same men a second time. Walk every FA list on the game
        manager and swap entries for the draft's live object by id, so
        exactly one live object exists per player.
        """
        try:
            league = getattr(self.game_manager, 'league', None)
            mgr = getattr(league, 'fantasy_draft_manager', None)
            if mgr is None:
                return
            by_id = {}
            for p in (getattr(mgr, 'all_players', None) or []):
                try:
                    pid = getattr(p, 'id', None)
                except Exception:
                    pid = None
                if pid is not None:
                    by_id.setdefault(pid, p)
            if not by_id:
                return
            seen_lists = set()
            for holder in (self.game_manager, league,
                           getattr(self.game_manager, 'database_manager',
                                   None)):
                if holder is None:
                    continue
                try:
                    fa_list = getattr(holder, 'free_agents', None)
                except Exception:
                    continue
                if not isinstance(fa_list, list) or id(fa_list) in seen_lists:
                    continue
                seen_lists.add(id(fa_list))
                for i, p in enumerate(fa_list):
                    try:
                        pid = getattr(p, 'id', None)
                    except Exception:
                        pid = None
                    live = by_id.get(pid)
                    if live is not None and live is not p:
                        fa_list[i] = live
        except Exception as e:
            print(f"fantasy FA reconcile failed: {e}")

    def _restore_playoff_bracket(self, league, data):
        """Rebuild the live playoff bracket from plain dicts."""
        if not data:
            return
        try:
            from playoff_system import PlayoffBracket, PlayoffSeries
            by_name = {getattr(t, 'team_name', ''): t
                       for t in getattr(league, 'teams', None) or []}
            b = PlayoffBracket(league)
            b.current_round = data.get('current_round', 'wild_card')
            b.is_projection = bool(data.get('is_projection', False))
            # Restore the series-id counter so later rounds mint fresh
            # ids. Old saves predate the field: recompute from the
            # highest id already present so nothing is ever reused.
            try:
                _seq = int(data.get('series_seq', 0) or 0)
            except (TypeError, ValueError):
                _seq = 0
            try:
                for _sd in data.get('series', None) or []:
                    _sid = str(_sd.get('series_id', '') or '')
                    _tail = _sid.rsplit('-', 1)[-1]
                    if _tail.isdigit():
                        _seq = max(_seq, int(_tail))
            except Exception:
                pass
            b._series_seq = _seq
            for name in data.get('eastern', None) or []:
                if name in by_name:
                    b.eastern_teams.append(by_name[name])
            for name in data.get('western', None) or []:
                if name in by_name:
                    b.western_teams.append(by_name[name])
            for i, t in enumerate(b.eastern_teams):
                t.standings_position = i + 1
            for i, t in enumerate(b.western_teams):
                t.standings_position = i + 1
            for sd in data.get('series', None) or []:
                t1 = by_name.get(sd.get('team1', ''))
                t2 = by_name.get(sd.get('team2', ''))
                if t1 is None or t2 is None:
                    continue
                s = PlayoffSeries(sd.get('round_name', ''), t1, t2)
                s.team1_wins = int(sd.get('t1_wins', 0) or 0)
                s.team2_wins = int(sd.get('t2_wins', 0) or 0)
                s.games_played = int(sd.get('games_played', 0) or 0)
                s.is_complete = bool(sd.get('is_complete', False))
                wname = sd.get('winner')
                s.winner = by_name.get(wname) if wname else None
                s.game_results = [dict(g) for g in
                                  sd.get('game_results', None) or []]
                # Dynamic scheduling state (absent on old saves: stays None).
                try:
                    s.series_id = sd.get('series_id', '') or ''
                    s.bracket_side = sd.get('bracket_side', '') or ''
                    _sd = sd.get('start_date')
                    s.start_date = (date.fromisoformat(_sd)
                                    if _sd else None)
                    _ed = sd.get('end_date')
                    s.end_date = (date.fromisoformat(_ed)
                                  if _ed else None)
                    s.game_dates = [date.fromisoformat(d)
                                    for d in sd.get('game_dates', None) or []]
                    # Hype state (absent on old saves: stays default).
                    try:
                        s.rivalry_heat = float(sd.get('rivalry_heat',
                                                      0.0) or 0.0)
                        s.hype_tags = list(sd.get('hype_tags', None) or [])
                        s.marquee = bool(sd.get('marquee', False))
                    except Exception:
                        pass
                except Exception:
                    pass
                rkey = sd.get('round', '')
                if rkey in b.playoff_series:
                    b.playoff_series[rkey].append(s)
            cname = data.get('champion')
            b.stanley_cup_champion = by_name.get(cname) if cname else None
            league.playoff_bracket = b
        except Exception:
            pass
    
    def _restore_team(self, team_data: Dict[str, Any]):
        """Restore a team from save data"""
        try:
            from game_classes import Team
            from types import SimpleNamespace
            
            team = Team(
                team_data.get('team_name', ''),
                team_data.get('city', ''),
                team_data.get('division', ''),
                team_data.get('conference', ''),
            )
            
            # Restore basic team info
            team.division = team_data.get('division', '')
            team.conference = team_data.get('conference', '')
            # League identity (NHL vs AHL). Old saves lack the key: infer
            # from division -- farm clubs have division "Unknown" (the same
            # discriminator the standings/snapshot code uses). Without this,
            # pre-fix saves load all 62 clubs as NHL and downstream filters
            # (schedule generator's 32-team check, draft lottery) admit AHL
            # clubs. BUG-014 follow-up.
            if 'league_name' in team_data:
                team.league_name = team_data['league_name']
            elif team_data.get('division', '') == 'Unknown':
                team.league_name = 'American Hockey League'
            else:
                team.league_name = getattr(team, 'league_name',
                                           'National Hockey League')
            # Self-heal: saves re-saved while corrupted (all 62 stamped NHL
            # by the pre-fix default) carry the wrong explicit value. Farm
            # clubs are the ones with division "Unknown" -- never a real
            # NHL club -- so stamp them back to the AHL unconditionally.
            if team_data.get('division', '') == 'Unknown' and \
                    team.league_name == 'National Hockey League':
                team.league_name = 'American Hockey League'
            team.standings_position = team_data.get('standings_position', 0)
            # Season record / identity (see _serialize_team). Old saves
            # lack these keys -> 0/False, exactly the previous behavior.
            # NOTE: _restore_user_team later re-stamps is_user_team from
            # the save's user_team name when present; is_human_managed is
            # only ever restored from here.
            for _field in ('wins', 'losses', 'ties', 'ot_losses',
                           'games_played', 'goals_for', 'goals_against',
                           'win_streak', 'longest_win_streak'):
                setattr(team, _field, _safe_int(team_data.get(_field, 0)))
            team.is_user_team = bool(team_data.get('is_user_team', False))
            team.is_human_managed = bool(
                team_data.get('is_human_managed', False))
            team.coaching_staff = team_data.get('coaching_staff', [])
            # Team staff (coaches/scouts). Old saves lack the key -> empty.
            try:
                team.staff = [
                    s for s in (self._restore_staff(d)
                                for d in (team_data.get('staff', None) or []))
                    if s is not None]
            except Exception:
                team.staff = []
            team.salary_cap_info = team_data.get('salary_cap_info', {})
            team.draft_picks = team_data.get('draft_picks', {})
            team.trade_block = team_data.get('trade_block', [])
            # Scouting shortlist: plain dicts; missing = old save -> empty.
            try:
                team.scout_shortlist = [dict(e) for e in
                                        (team_data.get('scout_shortlist', None) or [])]
            except Exception:
                team.scout_shortlist = []
            team.board_expectation = team_data.get('board_expectation')
            # Club finances + owner/board/fan state (Item 4). Old
            # saves lack the keys: finances backfill lazily via
            # ensure_finances (which also sets board budgets), the
            # rest keep dataclass defaults.
            _cf_saved = team_data.get('club_finances', None)
            if isinstance(_cf_saved, dict) and _cf_saved:
                team.club_finances = _plain_copy(_cf_saved)
            _ss_saved = team_data.get('scout_synthesis', None)
            if isinstance(_ss_saved, dict) and _ss_saved:
                team.scout_synthesis = _plain_copy(_ss_saved)
            _pb = _clamp_num(team_data.get('player_budget', 0) or 0,
                             0, 1_000_000_000, 0)
            if _pb:
                team.player_budget = _pb
            team.bonus_spent = _clamp_num(
                team_data.get('bonus_spent', 0) or 0,
                0, 1_000_000_000, 0)
            if team_data.get('board_confidence') is not None:
                try:
                    team.board_confidence = float(_clamp_num(
                        team_data.get('board_confidence'), 0, 100, 70))
                except Exception:
                    pass
            if team_data.get('fan_sentiment') is not None:
                try:
                    team.fan_sentiment = float(_clamp_num(
                        team_data.get('fan_sentiment'), 0, 100, 60))
                except Exception:
                    pass
            team.fan_sentiment_date = team_data.get('fan_sentiment_date')
            team.owner_meeting_cooldown_until = str(
                team_data.get('owner_meeting_cooldown_until') or '')
            team._team_talk_log = [
                str(d)[:10] for d in
                (team_data.get('team_talk_log') or [])
                if isinstance(d, str) and len(d) >= 10][-30:]
            team.fan_sentiment_trail = [
                dict(e) for e in
                (team_data.get('fan_sentiment_trail', None) or [])
                if isinstance(e, dict)]
            # Pre-season coach expectations meeting. Absent in old saves ->
            # no mandate, nothing pending.
            try:
                team.season_mandate = dict(team_data.get('season_mandate') or {}) or None
            except Exception:
                team.season_mandate = None
            team.season_meeting_pending = bool(team_data.get('season_meeting_pending', False))
            try:
                team.season_meeting_context = dict(team_data.get('season_meeting_context') or {})
            except Exception:
                team.season_meeting_context = {}
            # Quarterly coach check-ins. Absent in old saves -> nothing
            # pending; the history arrives inside season_mandate.
            team.checkin_pending = bool(team_data.get('checkin_pending', False))
            try:
                _cq = team_data.get('checkin_quarter')
                team.checkin_quarter = int(_cq) if _cq is not None else None
            except (TypeError, ValueError):
                team.checkin_quarter = None
            try:
                team.checkin_context = dict(team_data.get('checkin_context') or {})
            except Exception:
                team.checkin_context = {}
            # Hot-hand audition ledger (line_chemistry). Old saves lack the
            # key -> empty ledger; new auditions earn normally afterwards.
            try:
                team._lc_auditions = {
                    k: dict(v) for k, v in
                    (team_data.get('lc_auditions', None) or {}).items()}
            except Exception:
                team._lc_auditions = {}
            # Annual staff payroll budget. Absent in old saves -> market-tier
            # default so existing leagues get the rule without a wipe.
            try:
                from game_classes import default_staff_budget as _dsb
                team.staff_budget = _clamp_num(
                    team_data.get('staff_budget') or _dsb(
                        team_data.get('team_name', '')),
                    0, 1_000_000_000, 10_000_000)
            except Exception:
                team.staff_budget = 10_000_000
            # Normalize buyout years to int keys (JSON round-trip makes
            # them strings; expiry/charge compare against int years).
            team.buyout_cap_hits = {
                int(k): _clamp_num(v or 0, 0, 500_000_000, 0) for k, v in
                (team_data.get('buyout_cap_hits', {}) or {}).items()
                if str(k).lstrip('-').isdigit()}
            # Season-roll cap: team.salary_cap rises each rollover but
            # was never saved -- load rebuilt the $104M default and cap
            # space swung by the cumulative cap growth ($17.8M by 2029).
            _saved_cap = _clamp_num(team_data.get('salary_cap', 0) or 0,
                                    0, 1_000_000_000, 0)
            if _saved_cap:
                team.salary_cap = _saved_cap
            _saved_floor = _clamp_num(
                team_data.get('salary_floor', 0) or 0,
                0, 1_000_000_000, 0)
            if _saved_floor:
                team.salary_floor = _saved_floor
            team._cap_season_year = int(
                team_data.get('cap_season_year', 0) or 0)
            # Retained-salary ledger. Absent in old saves -> empty.
            team.retained_salary = [dict(e) for e in
                                    (team_data.get('retained_salary', None) or [])]
            # Seeded real-life dead-cap penalties. Absent in old saves -> 0.
            team.real_buyout_cap = _clamp_num(team_data.get('real_buyout_cap', 0) or 0, 0, 500_000_000, 0)
            team.real_retained_salary = _clamp_num(team_data.get('real_retained_salary', 0) or 0, 0, 500_000_000, 0)
            team.real_bonus_overage = _clamp_num(team_data.get('real_bonus_overage', 0) or 0, 0, 500_000_000, 0)
            team.real_dead_cap_seeded = bool(team_data.get('real_dead_cap_seeded', False))
            # Line matchup preferences. Absent in old saves -> all Auto.
            _lm = team_data.get('line_matchups') or {}
            _lmf = list(_lm.get('F') or [None] * 4)[:4]
            _lmd = list(_lm.get('D') or [None] * 3)[:3]
            team.line_matchups = {
                'F': _lmf + [None] * (4 - len(_lmf)),
                'D': _lmd + [None] * (3 - len(_lmd)),
            }
            # Retired numbers in the rafters + any queued pregame ceremony.
            # Absent in old saves -> empty / none, same as a fresh club.
            team.retired_numbers = [dict(r) for r in
                                    (team_data.get('retired_numbers', None) or [])]
            _pc = team_data.get('_pending_ceremony', None)
            team._pending_ceremony = dict(_pc) if isinstance(_pc, dict) else None
            # Iconic games: the franchise's remembered nights, with the
            # per-team starred flags. Absent in old saves -> empty.
            team.iconic_games = [dict(e) for e in
                                 (team_data.get('iconic_games', None) or [])
                                 if isinstance(e, dict)][:30]
            # Team dynamics feed + dressing-room story state. Absent in
            # old saves -> empty, same as a fresh club.
            team.dynamics_log = [dict(e) for e in
                                 (team_data.get('dynamics_log', None) or [])][-100:]
            _dr = team_data.get('dressing_room', None)
            team.dressing_room = {
                k: (list(v) if isinstance(v, list)
                    else (dict(v) if isinstance(v, dict) else v))
                for k, v in _dr.items()
            } if isinstance(_dr, dict) else {}
            # Pro-scout storyline state (steal/sell watches, filed tips).
            _sw = team_data.get('scout_watches', None) or {}
            for _w in ('steal_watch', 'sell_watch', 'scout_buy_tips',
                       'scout_sell_tips', 'tip_ledger'):
                try:
                    setattr(team, _w, {
                        k: dict(v) for k, v in
                        ((_sw.get(_w, None)) or {}).items()})
                except Exception:
                    setattr(team, _w, {})
            # Standing line-control decision. Absent = old save -> coach.
            team.line_control = team_data.get('line_control', None) or 'coach'
            # Tactics choices + earned familiarity + saved preferences.
            _tx = team_data.get('tactics', None) or {}
            team.tactic_even_strength = _tx.get('even_strength', 'Balanced')
            team.tactic_power_play = _tx.get('power_play', 'Offensive')
            team.tactic_penalty_kill = _tx.get('penalty_kill', 'Defensive')
            team.tactic_line_matching = _tx.get('line_matching', 'Standard')
            team.tactic_forecheck = _tx.get('forecheck', '2-1-2')
            team.tactic_offense = _tx.get('offense', 'Spread')
            try:
                team.tactics_familiarity = float(_clamp_num(
                    _tx.get('familiarity', 85) or 85, 0, 100, 85))
            except Exception:
                team.tactics_familiarity = 85.0
            team.tactics_installed_by = _tx.get('installed_by', None)
            team.preferred_tactics = dict(_tx.get('preferred', None) or {})
            # Live seven-module tactics dict (team.tactics). New saves
            # carry 'tactics_modules'; also accept a 'modules' entry
            # inside the legacy tactics dict. Old saves -> {} so
            # ensure_team_tactics() re-seeds identity defaults, as before.
            _modules = team_data.get('tactics_modules', None)
            if not isinstance(_modules, dict):
                _modules = _tx.get('modules', None)
            team.tactics = dict(_modules) if isinstance(_modules, dict) else {}
            # Parity-engine form/streak state.
            team._parity_state = dict(team_data.get('_parity_state', None) or {})
            # Analytics-GM identity.
            _ai = team_data.get('analytics_identity', None) or {}
            try:
                team.analytics_quality = int(_ai.get('quality', 35) or 0)
            except Exception:
                team.analytics_quality = 35
            try:
                team.analytics_philosophy = float(_ai.get('philosophy', 30.0) or 0.0)
            except Exception:
                team.analytics_philosophy = 30.0
            try:
                team.philosophy_baseline = float(_ai.get('baseline', 30.0) or 0.0)
            except Exception:
                team.philosophy_baseline = 30.0
            team._prev_gm_name = _ai.get('prev_gm_name', '') or ''
            # Analytics-hub snapshots (writer caps at 10).
            team.analytics_games = [dict(r) for r in
                                    (team_data.get('analytics_games', None) or [])][-10:]
            # GM name + profile. Absent in old saves -> defaults.
            team.gm_name = team_data.get('gm_name', None) or 'General Manager'
            # MP GM persistence. Absent in old saves -> unreserved.
            team.mp_gm_token = team_data.get('mp_gm_token', '') or ''
            team.mp_gm_name = team_data.get('mp_gm_name', '') or ''
            for _py in ('_offseason_prompt_year',
                        '_season_goals_prompt_year',
                        '_season_goals_auto_year'):
                try:
                    setattr(team, _py,
                            int(team_data.get(_py, 0) or 0))
                except Exception:
                    setattr(team, _py, 0)
            # Letter-change cooldown stamp. Absent in old saves -> None.
            _clc = team_data.get('_captaincy_last_change', None)
            team._captaincy_last_change = str(_clc) if _clc else None
            _gp = team_data.get('gm_profile', None)
            if isinstance(_gp, dict) and _gp:
                try:
                    from game_classes import GMProfile
                    import dataclasses
                    _gfields = {f.name for f in dataclasses.fields(GMProfile)}
                    team.gm_profile = GMProfile(**{
                        k: v for k, v in _gp.items() if k in _gfields})
                except Exception:
                    pass
            
            # Restore team stats
            if 'stats' in team_data:
                team.stats = self._restore_team_stats(team_data['stats'])
            else:
                team.stats = SimpleNamespace()
            
            # Restore players. Dropped players are logged loudly (team,
            # pool, count) but do not fail the load: one corrupt player
            # record in an old save must not make the whole save
            # unloadable. Structural failure is reserved for lost teams.
            for _pool in ('roster', 'ahl_roster', 'prospects'):
                _serialized = team_data.get(_pool, []) or []
                _restored = [self._restore_player(p) for p in _serialized]
                _kept = [p for p in _restored if p is not None]
                if len(_kept) != len(_serialized):
                    self._note_restore_warning(
                        f"team {team.team_name!r} lost "
                        f"{len(_serialized) - len(_kept)} of "
                        f"{len(_serialized)} players from {_pool} "
                        f"during restore")
                setattr(team, _pool, _kept)

            # Dressed lineup: re-link serialized player IDs against the
            # rebuilt rosters. Old saves lack the key -> {} (coach /
            # best-lines fallback, as before).
            _lineup_data = team_data.get('lineup', None)
            if isinstance(_lineup_data, dict) and _lineup_data:
                _by_id = {}
                for _pool in ('roster', 'ahl_roster', 'prospects'):
                    for _p in getattr(team, _pool, []) or []:
                        _pid = _lineup_pid(_p)
                        if _pid is not None:
                            _by_id[_pid] = _p
                _missing = []
                team.lineup = _restore_lineup(_lineup_data, _by_id,
                                              _missing)
                if _missing:
                    # One aggregate repair line per team (old saves with
                    # stale slots), not one warning per slot.
                    logger.warning(
                        "Lineup repair %s: dropped %d slot(s) referencing "
                        "missing player ids %s",
                        getattr(team, 'team_name', '?'), len(_missing),
                        sorted({str(m) for m in _missing})[:10])
            else:
                team.lineup = {}

            # D41 Phase 1: restore lightweight AHL standings record.
            # Absent in old saves -> ensure_ahl_record backfills on use.
            try:
                _ar = team_data.get('ahl_record', None)
                team.ahl_record = dict(_ar) if isinstance(_ar, dict) else None
            except Exception:
                pass

            # Restore inbox. Absent in old saves -> fresh empty inbox.
            try:
                from game_classes import EmailMessage, EmailInbox
                inbox = EmailInbox()
                for md in team_data.get('inbox', []) or []:
                    msg = EmailMessage.from_dict(md) if isinstance(md, dict) else None
                    if msg is not None:
                        inbox.messages.append(msg)
                inbox.unread_count = sum(1 for m in inbox.messages if not m.is_read)
                inbox.total_messages = len(inbox.messages)
                team.inbox = inbox
            except Exception:
                pass

            return team

        except Exception as e:
            print(f"Error restoring team: {e}")
            logger.exception("Error restoring team %s",
                             (team_data or {}).get('team_name', '?')
                             if isinstance(team_data, dict) else '?')
            return None
    
    def _clamp_restored_player(self, player):
        """Bound restored ratings/age to the native scales.

        Bulk restore is a raw __dict__ update, so an edited/corrupt
        save could inject shooting=9999 / skating=-500 / age=9 and
        the sim would price it verbatim. Clamp, never reject: a
        damaged save still loads, just sane."""
        try:
            for _f in self._SCALE_100_PLAYER_FIELDS:
                _v = getattr(player, _f, None)
                if isinstance(_v, (int, float)) and not isinstance(
                        _v, bool):
                    setattr(player, _f, _clamp_num(_v, 1, 100, 50))
            for _f, _lo, _hi, _d in (('morale', 0, 100, 60),
                                     ('condition', 0, 100, 100),
                                     ('injury_proneness', 0, 100, 30)):
                _v = getattr(player, _f, None)
                if isinstance(_v, (int, float)) and not isinstance(
                        _v, bool) and _v:
                    setattr(player, _f, _clamp_num(_v, _lo, _hi, _d))
            _age = getattr(player, 'age', None)
            if isinstance(_age, (int, float)) and not isinstance(
                    _age, bool):
                player.age = _clamp_num(_age, 14, 60, 25)
        except Exception:
            pass
        return player

    def _restore_player(self, player_data: Dict[str, Any]):
        """Restore a player from save data"""
        try:
            from game_classes import Player, PlayerStats, Contract, PlayerPosition
            
            if not player_data:
                return None

            # Resolve primary position first (required positional arg)
            primary_position = _enum_from_name_or_value(
                PlayerPosition, player_data.get('primary_position'),
                PlayerPosition.CENTER)

            # Create player with basic info
            player = Player(
                player_data.get('first_name', ''),
                player_data.get('last_name', ''),
                player_data.get('age', 25),
                primary_position,
            )
            
            # Bulk restore (beta9): real rows are __dict__ dumps --
            # one C dict update instead of ~150 setattr + endswith
            # checks per player. Rows with a property key, a
            # non-str key, or under the 1-50 migration take the
            # original loop below, semantics unchanged.
            if not getattr(self, '_migrate_50_to_100', False) and \
                    set(map(type, player_data)) <= {str} and \
                    not (_property_keys(Player) & player_data.keys()):
                data = dict(player_data)
                for _k in ('first_name', 'last_name', 'age',
                           'primary_position'):
                    data.pop(_k, None)
                if data.get('contract'):
                    data['contract'] = self._restore_contract(
                        data['contract'])
                for _k in _POTENTIAL_KEYS:
                    if isinstance(data.get(_k), dict):
                        data[_k] = _restore_potential(data[_k])
                for _k in ('stats', 'playoff_stats', 'ahl_stats',
                           'ahl_playoff_stats'):
                    if data.get(_k):
                        data[_k] = self._restore_player_stats(data[_k])
                for _k in [k for k in data if k.endswith('_date')]:
                    if data[_k]:
                        try:
                            data[_k] = datetime.fromisoformat(
                                data[_k]).date()
                        except Exception:
                            del data[_k]
                player.__dict__.update(data)
                return self._clamp_restored_player(player)

            # Restore all player attributes
            for key, value in player_data.items():
                if key in ['first_name', 'last_name', 'age', 'primary_position']:
                    continue  # Already set
                elif key == 'contract' and value:
                    player.contract = self._restore_contract(value)
                elif key in _POTENTIAL_KEYS and isinstance(value, dict):
                    # Plain-dict form written by _serialize_player;
                    # rebuild the object consumers call methods on.
                    # (Legacy pickle rows carry the live object and
                    # fall through to the plain setattr below.)
                    setattr(player, key, _restore_potential(value))
                elif key == 'stats' and value:
                    player.stats = self._restore_player_stats(value)
                elif key == 'playoff_stats' and value:
                    player.playoff_stats = self._restore_player_stats(value)
                elif key in ('ahl_stats', 'ahl_playoff_stats') and value:
                    setattr(player, key,
                            self._restore_player_stats(value))
                elif key.endswith('_date') and value:
                    # Handle date fields
                    try:
                        setattr(player, key, datetime.fromisoformat(value).date())
                    except:
                        pass
                else:
                    # Legacy 1-50 -> 1-100 migration (save v1.x)
                    if getattr(self, '_migrate_50_to_100', False) \
                            and key in MIGRATE_50_TO_100_ATTRS \
                            and isinstance(value, (int, float)):
                        value = max(1, min(100, int(round(value * 2))))
                    setattr(player, key, value)

            return self._clamp_restored_player(player)

        except Exception as e:
            print(f"Error restoring player: {e}")
            logger.exception(
                "Error restoring player %s %s (id=%s)",
                (player_data or {}).get('first_name', '?')
                if isinstance(player_data, dict) else '?',
                (player_data or {}).get('last_name', '?')
                if isinstance(player_data, dict) else '?',
                (player_data or {}).get('id', '?')
                if isinstance(player_data, dict) else '?')
            return None
    
    @staticmethod
    def _clamp_restored_contract(contract):
        """Bound contract money/term fields (edited-save guard):
        no negative salary/bonus, no 99-year term, no negative
        pending-extension terms resurrecting at rollover."""
        try:
            for _f, _hi in (('salary', 100_000_000),
                            ('signing_bonus', 100_000_000),
                            ('performance_bonus', 100_000_000),
                            ('ahl_salary', 100_000_000),
                            ('pending_extension_salary', 100_000_000),
                            ('pending_extension_base_salary',
                             100_000_000)):
                _v = getattr(contract, _f, None)
                if isinstance(_v, (int, float)) and not isinstance(
                        _v, bool):
                    setattr(contract, _f, _clamp_num(_v, 0, _hi, 0))
            for _f, _hi in (('years_remaining', 12),
                            ('pending_extension_years', 8),
                            ('modified_ntc_teams', 32)):
                _v = getattr(contract, _f, None)
                if isinstance(_v, (int, float)) and not isinstance(
                        _v, bool):
                    setattr(contract, _f, _clamp_num(_v, 0, _hi, 0))
        except Exception:
            pass
        return contract

    def _restore_contract(self, contract_data: Dict[str, Any]):
        """Restore a contract from save data"""
        try:
            from game_classes import Contract
            
            contract = Contract(
                _clamp_num(contract_data.get('salary', 750000),
                           0, 100_000_000, 750000),
                _clamp_num(contract_data.get('years_remaining', 1),
                           0, 12, 1)
            )
            
            if set(map(type, contract_data)) <= {str} and \
                    not (_property_keys(Contract)
                         & contract_data.keys()):
                data = dict(contract_data)
                data.pop('salary', None)
                data.pop('years_remaining', None)
                for _k in [k for k in data if k.endswith('_date')]:
                    if data[_k]:
                        try:
                            data[_k] = datetime.fromisoformat(
                                data[_k]).date()
                        except Exception:
                            del data[_k]
                contract.__dict__.update(data)
                return self._clamp_restored_contract(contract)

            # Restore other contract fields
            for key, value in contract_data.items():
                if key in ['salary', 'years_remaining']:
                    continue
                elif key.endswith('_date') and value:
                    try:
                        setattr(contract, key, datetime.fromisoformat(value).date())
                    except:
                        pass
                else:
                    setattr(contract, key, value)

            return self._clamp_restored_contract(contract)
            
        except Exception as e:
            print(f"Error restoring contract: {e}")
            return None
    
    def _restore_player_stats(self, stats_data: Dict[str, Any]):
        """Restore player statistics"""
        try:
            from game_classes import PlayerStats
            
            stats = PlayerStats()
            if set(map(type, stats_data)) <= {str} and \
                    not (_property_keys(PlayerStats)
                         & stats_data.keys()):
                stats.__dict__.update(stats_data)
                return stats
            for key, value in stats_data.items():
                setattr(stats, key, value)
            return stats
            
        except Exception as e:
            print(f"Error restoring player stats: {e}")
            from game_classes import PlayerStats
            return PlayerStats()
    
    def _restore_team_stats(self, stats_data: Dict[str, Any]):
        """Restore team statistics"""
        try:
            from types import SimpleNamespace
            
            stats = SimpleNamespace()
            
            for key, value in stats_data.items():
                setattr(stats, key, value)
            
            return stats
            
        except Exception as e:
            print(f"Error restoring team stats: {e}")
            from types import SimpleNamespace
            return SimpleNamespace()
    
    def _restore_user_team(self, user_team_name: str) -> bool:
        """Restore the user's selected team. True only when the named
        club was found and stamped; False leaves user_team cleared."""
        try:
            if hasattr(self.game_manager, 'league') and self.game_manager.league:
                for team in self.game_manager.league.teams:
                    if team.team_name == user_team_name:
                        self.game_manager.user_team = team
                        # Stamp the flag: weekly ticks branch on it, and old
                        # saves predate the flag entirely. Clear every team
                        # first so a stale flag can never leave two user
                        # clubs behind.
                        try:
                            for t in self.game_manager.league.teams:
                                t.is_user_team = False
                            team.is_user_team = True
                        except Exception:
                            pass
                        return True
        except Exception as e:
            print(f"Error restoring user team: {e}")
        return False
    
    def _restore_schedule(self, schedule_data: list):
        """Restore the game schedule"""
        try:
            if not hasattr(self.game_manager, 'league') or not self.game_manager.league:
                return
            
            schedule = []
            for game_data in schedule_data:
                try:
                    game_date = datetime.fromisoformat(game_data['date']).date()

                    # NHL special events: restore as (date, 'NHL_EVENT', meta) tuples
                    if game_data.get('nhl_event') or game_data.get('home_team') == 'NHL_EVENT':
                        meta = {}
                        if game_data.get('event_type'):
                            meta['type'] = game_data['event_type']
                        if game_data.get('event_title'):
                            meta['title'] = game_data['event_title']
                        if game_data.get('event_description'):
                            meta['description'] = game_data['event_description']
                        schedule.append((game_date, 'NHL_EVENT', meta))
                        continue

                    # Find teams by name
                    home_team = None
                    away_team = None
                    
                    for team in self.game_manager.league.teams:
                        if team.team_name == game_data['home_team']:
                            home_team = team
                        if team.team_name == game_data['away_team']:
                            away_team = team
                    
                    if home_team and away_team:
                        from datetime import time as dt_time
                        _restored = {
                            'date': game_date,
                            'home_team': home_team,
                            'away_team': away_team,
                            'time': dt_time(19, 0),
                            'league': game_data.get('league', ''),
                        }
                        if game_data.get('outdoor'):
                            _restored['outdoor'] = game_data['outdoor']
                        # Preseason stamp round-trip: a reloaded September
                        # career must quick-sim exhibitions (no standings,
                        # no stats), not treat them as real games.
                        if game_data.get('preseason'):
                            _restored['preseason'] = True
                        # Played-flag round-trip (sweep Run 11): a reloaded
                        # schedule must remember which games were played.
                        if game_data.get('played'):
                            _restored['played'] = True
                        if game_data.get('home_score') is not None:
                            _restored['home_score'] = game_data['home_score']
                            _restored['away_score'] = game_data.get('away_score')
                            _restored['overtime'] = bool(game_data.get('overtime'))
                            _restored['shootout'] = bool(game_data.get('shootout'))
                        if game_data.get('watched'):
                            _restored['watched'] = True
                        # BUG-002 fix (2026-10-03): playoff stamps round-trip.
                        if game_data.get('playoff'):
                            _restored['playoff'] = True
                            _restored['event_type'] = game_data.get('event_type') or 'PLAYOFF'
                            if game_data.get('series_id'):
                                _restored['series_id'] = game_data['series_id']
                            if game_data.get('series_game'):
                                _restored['series_game'] = game_data['series_game']
                            if game_data.get('round_name'):
                                _restored['round_name'] = game_data['round_name']
                            if game_data.get('round_key'):
                                _restored['round_key'] = game_data['round_key']
                            if game_data.get('marquee'):
                                _restored['marquee'] = True
                            _restored['hype_tags'] = list(game_data.get('hype_tags') or [])
                        schedule.append(_restored)
                    else:
                        # Teams not found by name -- log instead of silently dropping
                        print(f"WARNING: Skipping schedule restore, team not found: "
                              f"{game_data.get('away_team')} @ {game_data.get('home_team')} "
                              f"on {game_data.get('date')}")
                except Exception as e:
                    print(f"WARNING: Skipping schedule entry on restore error: {game_data!r} ({e})")
                    continue
            
            self.game_manager.league.schedule = schedule
            
        except Exception as e:
            print(f"Error restoring schedule: {e}")
    
    def _restore_free_agents(self, free_agents_data: list):
        """Restore free agent players"""
        try:
            free_agents = []
            _seen=set()
            _dropped = 0
            for player_data in free_agents_data or []:
                if not isinstance(player_data, dict):
                    _dropped += 1
                    continue
                _pid=player_data.get('id')
                if _pid is not None and _pid in _seen:
                    _dropped += 1
                    continue
                player = self._restore_player(player_data)
                if player:
                    _seen.add(_pid); free_agents.append(player)
                else:
                    _dropped += 1
            if _dropped:
                self._note_restore_warning(
                    f"free-agent restore dropped {_dropped} of "
                    f"{len(free_agents_data or [])} entries")

            gm=getattr(self.game_manager,'game_manager',self.game_manager)
            # Every holder gets the SAME list: a stale gm.free_agents
            # mirror resurrects the pre-load pool on the next save's
            # union serialize (pool gain/loss root).
            if getattr(gm,'league',None) is not None: gm.league.free_agents=free_agents
            try: gm.free_agents=free_agents
            except Exception: pass
            if self.game_manager is not gm:
                try: self.game_manager.free_agents=free_agents
                except Exception: pass
            dbm=getattr(gm,'database_manager',None)
            if dbm is not None:
                dbm.free_agents=free_agents
                try: dbm.all_players=gm.league.get_all_players()
                except Exception: pass

        except Exception as e:
            self._note_restore_warning(
                f"free-agent restore failed: {e}")

    # Fields that live on the native 1-100 scale (post-rescale this is every
    # attribute: players, morale, injury proneness, and all staff fields).
    _SCALE_100_PLAYER_FIELDS = (
        'acceleration', 'adaptability', 'aggressiveness', 'agility',
        'anticipation', 'backhand', 'balance', 'bodycheck', 'breakaway_skill',
        'breakout_passes', 'checking', 'coachability', 'composure',
        'confidence', 'consistency', 'creativity', 'decision_making',
        'defensive_awareness', 'deflections', 'deking', 'determination',
        'discipline', 'durability', 'endurance', 'faceoff_wins', 'faceoffs',
        'first_pass', 'flair', 'focus', 'forechecking', 'glove_hand',
        'goaltending', 'hockey_iq', 'important_matches', 'leadership',
        'loose_puck', 'off_the_puck', 'offensive_awareness', 'one_timer',
        'passing', 'passing_accuracy', 'passing_creativity', 'pokecheck',
        'positioning', 'pressure_player', 'puck_handling', 'puck_protection',
        'rebound_control', 'reflexes', 'screen_shots', 'shooting',
        'shooting_accuracy', 'shooting_power', 'shot_blocking', 'skating',
        'slapshot', 'speed', 'stamina', 'stick_side', 'stickhandling',
        'strength', 'teamwork', 'vision', 'work_ethic', 'wristshot',
    )

    def _migrate_legacy_attribute_scale(self, stamped_scale=None):
        """Double legacy ~50-scale attributes to the native 1-100 scale.

        Saves written before the scale audit store attributes around 25-50.
        Detection uses the league-wide mean of core attributes (legacy ~= 35,
        current ~= 72), so a single weak prospect can never trigger it.
        Runs once per load; already-migrated saves are detected as current.

        Saves stamped with attribute_scale >= 100 are NEVER migrated: the
        mean heuristic misfires on modern databases (large prospect pools
        drag the sampled mean under the 58 threshold), silently inflating
        attributes toward 100 on every first load.
        """
        if stamped_scale is not None and stamped_scale >= 100:
            return  # modern save; nothing to do
        gm = self.game_manager
        league = getattr(gm, 'league', None)
        if not league or not getattr(league, 'teams', None):
            return
        players = []
        for team in league.teams:
            for pool in ('roster', 'ahl_roster', 'prospects'):
                players.extend(getattr(team, pool, None) or [])
        dbm = getattr(gm, 'database_manager', None)
        if dbm is not None:
            players.extend(getattr(dbm, 'free_agents', None) or [])
        else:
            players.extend(getattr(league, 'free_agents', None) or [])
        for dc in (getattr(gm, 'draft_classes', None) or {}).values():
            players.extend(dc if isinstance(dc, list) else [])
        players = [p for p in players if p is not None]
        if len(players) < 20:
            return
        sample = []
        for p in players[:400]:
            for f in ('skating', 'shooting', 'passing'):
                v = getattr(p, f, None)
                if isinstance(v, (int, float)):
                    sample.append(v)
        if not sample:
            return
        mean = sum(sample) / len(sample)
        if mean >= 58:
            return  # current 1-100 scale; nothing to do
        migrated = 0
        for p in players:
            for f in self._SCALE_100_PLAYER_FIELDS:
                v = getattr(p, f, None)
                if isinstance(v, (int, float)) and v < 62:
                    setattr(p, f, min(100, int(round(v * 2))))
                    migrated += 1
            # Morale was 1-10, injury proneness 1-20 on legacy saves.
            v = getattr(p, 'morale', None)
            if isinstance(v, (int, float)) and v <= 10:
                setattr(p, 'morale', min(100, int(round(v * 10))))
                migrated += 1
            v = getattr(p, 'injury_proneness', None)
            if isinstance(v, (int, float)) and v <= 20:
                setattr(p, 'injury_proneness', min(100, int(round(v * 5))))
                migrated += 1
        # Staff: all 22 coaching attributes were 1-20, morale 5-17,
        # reputation 5-15. Post-rescale everything is 1-100.
        staff_fields = (
            'coaching_forwards', 'coaching_defensemen', 'coaching_goalies',
            'tactical_knowledge', 'game_preparation', 'match_preparation',
            'working_with_youngsters', 'player_development', 'man_management',
            'motivating', 'discipline', 'leadership',
            'judging_player_ability', 'judging_player_potential',
            'media_handling', 'determination', 'adaptability',
            'level_of_discipline', 'attacking_coaching', 'defensive_coaching',
            'mental_coaching', 'technical_coaching',
        )
        for team in league.teams:
            for s in getattr(team, 'staff', None) or []:
                for f in staff_fields:
                    v = getattr(s, f, None)
                    if isinstance(v, (int, float)) and v <= 20:
                        setattr(s, f, min(100, int(round(v * 5))))
                        migrated += 1
                v = getattr(s, 'morale', None)
                if isinstance(v, (int, float)) and v <= 20:
                    setattr(s, 'morale', min(100, int(round(v * 5))))
                    migrated += 1
                v = getattr(s, 'reputation', None)
                if isinstance(v, (int, float)) and v <= 20:
                    setattr(s, 'reputation', min(100, int(round(v * 5))))
                    migrated += 1
        print(f"Migrated {len(players)} players from legacy attribute scale "
              f"({migrated} fields doubled, mean was {mean:.1f})")

    def _detect_scale_corruption(self):
        """Flag saves whose attributes were maxed by the double-migration bug.

        A healthy league has a league-wide attribute mean around ~72 with a
        real distribution. A mean above 90 means the distribution collapsed
        to the 100 clamp -- the signature of the old double-migration bug
        (Sep-2026: version='1.0' + attribute_scale=100 saves migrated on
        every load, then persisted). Sets self._scale_corruption_detected;
        load_game() surfaces the warning. Never blocks the load -- the user
        decides what to do with their save.
        """
        self._scale_corruption_detected = False
        self._scale_corruption_detail = ""
        try:
            gm = self.game_manager
            league = getattr(gm, 'league', None)
            if not league or not getattr(league, 'teams', None):
                return
            players = []
            for team in league.teams:
                for pool in ('roster', 'ahl_roster', 'prospects'):
                    players.extend(getattr(team, pool, None) or [])
            players = [p for p in players if p is not None]
            if len(players) < 20:
                return
            sample = []
            for p in players[:400]:
                for f in ('skating', 'shooting', 'passing'):
                    v = getattr(p, f, None)
                    if isinstance(v, (int, float)):
                        sample.append(v)
            if not sample:
                return
            mean = sum(sample) / len(sample)
            if mean > 90:
                self._scale_corruption_detected = True
                self._scale_corruption_detail = (
                    f"league-wide attribute mean {mean:.1f} over "
                    f"{len(sample)} samples ({len(players)} players)")
                print(f"WARNING: {self._scale_corruption_detail} -- this save "
                      f"looks corrupted by the old double-migration bug "
                      f"(attributes maxed toward 100).")
        except Exception as e:
            print(f"Scale-corruption check skipped: {e}")
    
    def _restore_settings(self, settings_data: Dict[str, Any]):
        """Restore game settings"""
        try:
            if not hasattr(self.game_manager, 'settings'):
                self.game_manager.settings = {}
            
            self.game_manager.settings.update(settings_data)
            
        except Exception as e:
            print(f"Error restoring settings: {e}")
    
    def _is_compatible_version(self, version: str) -> bool:
        """Compatible iff not from a newer build (legacy 1.x migrates)."""
        return _parse_version(version) <= _parse_version(
            SAVE_VERSION_100_SCALE)
    
    # ------------------------------------------------------------------
    # Native autosave: game-day based + persisted (fix2 lane B).
    # The legacy autosave() below is real-time based and only ever
    # called by the Tk app; the native build calls autosave_game_day()
    # from GameManager.simulate_day() after the date actually advances.
    # ------------------------------------------------------------------
    AUTOSAVE_SETTINGS_NAME = "autosave_settings.json"
    AUTOSAVE_KEEP = 3  # rotating autosave_*.hm files retained

    def _autosave_settings_path(self):
        return os.path.join(self.save_directory,
                            self.AUTOSAVE_SETTINGS_NAME)

    @staticmethod
    def _as_game_date(value):
        """Normalize date/datetime/ISO-str -> date, else None."""
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value)[:10])
        except Exception:
            return None

    def load_autosave_settings(self):
        """Load persisted enabled/frequency/last-game-date.

        Missing file = defaults (enabled, every 7 game days, never
        autosaved). Corrupt file = defaults + loud print, never a
        silent claim that settings were honored. Re-loads when
        save_directory was reassigned after construction (tests/tools).
        Returns True if a settings file was read."""
        self._autosave_settings_dir = self.save_directory
        path = self._autosave_settings_path()
        if not os.path.isfile(path):
            return False
        try:
            import json as _json
            with open(path, encoding="utf-8") as _f:
                data = _json.load(_f)
            self.autosave_enabled = bool(data.get("enabled", True))
            freq = int(data.get("frequency_days", 7))
            self.autosave_frequency = freq if 0 <= freq <= 365 else 7
            self.last_autosave_game_date = self._as_game_date(
                data.get("last_game_date"))
            return True
        except Exception as e:
            print(f"Autosave settings unreadable ({path}): {e}; "
                  "using defaults (on, every 7 game days)")
            self.autosave_enabled = True
            self.autosave_frequency = 7
            self.last_autosave_game_date = None
            return False

    def _ensure_autosave_settings_current(self):
        if self._autosave_settings_dir != self.save_directory:
            # Directory reassigned: settings belong to the new dir.
            self.autosave_enabled = True
            self.autosave_frequency = 7
            self.last_autosave_game_date = None
            self.load_autosave_settings()

    def persist_autosave_settings(self):
        """Atomically write settings; True on success."""
        try:
            import json as _json
            os.makedirs(self.save_directory, exist_ok=True)
            path = self._autosave_settings_path()
            tmp = path + ".tmp"
            last = self._as_game_date(self.last_autosave_game_date)
            with open(tmp, "w", encoding="utf-8") as _f:
                _json.dump({
                    "enabled": bool(self.autosave_enabled),
                    "frequency_days": int(self.autosave_frequency),
                    "last_game_date": last.isoformat() if last else None,
                }, _f, indent=1)
            os.replace(tmp, path)
            self._autosave_settings_dir = self.save_directory
            return True
        except Exception as e:
            print(f"Autosave settings persist failed: {e}")
            return False

    def set_autosave_config(self, enabled, frequency_days):
        """Set + persist autosave config. Returns True only if the
        settings file was actually written (UI must not claim success
        otherwise)."""
        self._ensure_autosave_settings_current()
        freq = int(frequency_days)
        if not 0 <= freq <= 365:
            raise ValueError("frequency must be 0-365 game days")
        self.autosave_enabled = bool(enabled)
        self.autosave_frequency = freq
        return self.persist_autosave_settings()

    def autosave_game_day(self, game_date):
        """Write an autosave if due on this GAME date.

        Due when enabled, frequency > 0, and either no autosave has
        run yet (first day advance) or >= frequency game days have
        passed since last_autosave_game_date (a backwards date --
        older save loaded -- is also due: new timeline). Synchronous
        on purpose: the legacy background thread serialized live
        objects while the sim could mutate them. Keeps the newest
        AUTOSAVE_KEEP autosave_*.hm files. Returns the filename
        written, or None when not due / disabled / failed. Failure
        does not advance last_autosave_game_date, so the next day
        advance retries. Never raises into the GUI."""
        try:
            self._ensure_autosave_settings_current()
            cur = self._as_game_date(game_date)
            if cur is None or not self.autosave_enabled:
                return None
            freq = int(self.autosave_frequency or 0)
            if freq <= 0:
                return None
            last = self._as_game_date(self.last_autosave_game_date)
            if last is not None and 0 <= (cur - last).days < freq:
                return None
            filename = f"autosave_{cur.isoformat()}.hm"
            if not self.save_game(filename):
                print(f"Autosave FAILED for game date {cur} "
                      "(will retry on next day advance)")
                return None
            self.last_autosave_game_date = cur
            self.persist_autosave_settings()
            self._prune_autosaves()
            print(f"Autosave completed: {filename} (game date {cur})")
            return filename
        except Exception as e:
            print(f"Error during game-day autosave: {e}")
            return None

    def _prune_autosaves(self):
        try:
            import glob as _glob
            files = _glob.glob(os.path.join(self.save_directory,
                                            "autosave_*.hm"))
            files.sort(key=lambda f: os.path.getmtime(f), reverse=True)
            for stale in files[self.AUTOSAVE_KEEP:]:
                try:
                    os.remove(stale)
                except OSError as e:
                    print(f"Autosave prune could not remove {stale}: {e}")
        except Exception as e:
            print(f"Autosave prune failed: {e}")

    def autosave(self):
        """LEGACY real-time autosave (Tk app only). Native build uses
        autosave_game_day(); do not wire this to day advance -- its
        frequency counts wall-clock days, not game days."""
        try:
            if not self.autosave_enabled:
                return
            
            current_time = datetime.now()
            
            # Check if autosave is needed
            if self.last_autosave is None:
                time_since_last = timedelta(days=999)  # Force first autosave
            else:
                time_since_last = current_time - self.last_autosave
            
            if time_since_last.days >= self.autosave_frequency:
                # Generate autosave filename
                timestamp = current_time.strftime("%Y%m%d_%H%M%S")
                autosave_filename = f"autosave_{timestamp}.hm"
                
                # Perform autosave in background thread
                def background_save():
                    success = self.save_game(autosave_filename)
                    if success:
                        print(f"Autosave completed: {autosave_filename}")
                
                save_thread = threading.Thread(target=background_save, daemon=True)
                save_thread.start()
        
        except Exception as e:
            print(f"Error during autosave: {e}")
    
    # NOTE: get_save_files() is defined once, above (near load_game).
    # A duplicate definition here used to shadow it.


class SaveLoadView(ctk.CTkFrame):
    """UI view for saving and loading games (full-screen).

    Blocking callers (e.g. the exit-to-desktop flow) should pass
    ``on_done`` -- it is called with a result dict
    ``{'saved': bool, 'cancelled': bool, 'loaded': bool,
    'loaded_path': str|None}`` before the view closes.
    """

    def __init__(self, parent, app=None, mode='save', on_done=None):
        if not SAVE_UI_AVAILABLE:
            raise RuntimeError(
                "legacy Tk save view unavailable: "
                + str(_SAVE_UI_IMPORT_ERROR)
                + ". Use the native save screen; saving/loading "
                  "themselves do not need Tk/CTk.")
        _ensure_legacy_ui_imports()
        ctk.CTkFrame.__init__(self, parent)
        self.app = app if app is not None else parent
        self._close_screen = None  # set by show_screen() or the SaveLoadWindow wrapper
        self.configure(fg_color=BG)
        self.mode = mode  # 'save' or 'load'
        self.on_done = on_done
        self.save_manager = GameSaveManager(self.app)
        self.save_completed = False  # Flag for exit handling
        self.loaded_file_path = None  # For load mode integration
        self.was_cancelled = False  # Track if dialog was cancelled

        self._create_interface()
        self._refresh_file_list()


    def _show_banner(self, text, kind="info"):
        """Show an in-view message banner (replaces messagebox popups)."""
        colors = {"info": ("#1a3a5c", "#4a9eff"), "error": ("#5c1a1a", "#ff6b6b"),
                  "warn": ("#5c4a1a", "#ffcc00"), "ok": ("#1a5c2a", "#51cf66")}
        bg, fg = colors.get(kind, colors["info"])
        banner = getattr(self, "_banner", None)
        if banner is None:
            try:
                import customtkinter as ctk
                banner = ctk.CTkLabel(self, text="", fg_color=bg, text_color=fg,
                                      corner_radius=6)
                banner.pack(fill="x", padx=12, pady=(8, 0))
                try:
                    banner.lower()
                except Exception:
                    pass
                self._banner = banner
            except Exception:
                return
        banner.configure(text=text, fg_color=bg, text_color=fg)
        # auto-clear after 6s
        try:
            after = getattr(self, "_banner_after", None)
            if after:
                self.after_cancel(after)
            self._banner_after = self.after(6000, lambda: banner.configure(text=""))
        except Exception:
            pass

    def _ask_confirm(self, text, on_yes, on_no=None):
        """Show an in-view Yes/No panel (replaces messagebox.askyesno)."""
        old = getattr(self, "_confirm_panel", None)
        if old is not None:
            try:
                old.destroy()
            except Exception:
                pass
        import customtkinter as ctk
        panel = ctk.CTkFrame(self, fg_color="#2a2a3a", corner_radius=8)
        # Overlay centered: packing appended the panel below the file
        # list, pushing Yes/No below the fold -- load could never be
        # confirmed at normal window sizes.
        panel.place(relx=0.5, rely=0.5, anchor="center")
        panel.lift()
        ctk.CTkLabel(panel, text=text, wraplength=520).pack(padx=12, pady=(10, 6))
        btns = ctk.CTkFrame(panel, fg_color="transparent")
        btns.pack(pady=(0, 10))

        def _yes():
            try:
                panel.destroy()
            except Exception:
                pass
            self._confirm_panel = None
            on_yes()

        def _no():
            try:
                panel.destroy()
            except Exception:
                pass
            self._confirm_panel = None
            if on_no:
                on_no()

        ctk.CTkButton(btns, text="Yes", command=_yes, width=90).pack(side="left", padx=6)
        ctk.CTkButton(btns, text="No", command=_no, width=90).pack(side="left", padx=6)
        self._confirm_panel = panel

    def close_view(self):
        """Close this screen (dashboard in screen mode, card in popup mode)."""
        fn = getattr(self, '_close_screen', None)
        if callable(fn):
            fn()
        else:
            self.destroy()

    def refresh(self):
        """Re-entrant refresh for screen-cache hits (gating Phase 1).

        Mode is fixed per screen id ('save_game' <-> mode='save',
        'load_game' <-> mode='load'), so the refresh only re-syncs the
        save lists -- a parked view never shows stale saves. In-progress
        input (typed save name, open confirm panels) is left alone.
        """
        try:
            self._refresh_file_list()
        except Exception:
            pass
        try:
            self._refresh_quick_save_slots()
        except Exception:
            pass

    def _notify_done(self, result):
        """Fire the on_done callback (blocking-flow replacement)."""
        cb = getattr(self, 'on_done', None)
        if callable(cb):
            try:
                cb(result)
            except Exception:
                pass

    def _result(self):
        return {'saved': self.save_completed,
                'cancelled': self.was_cancelled,
                'loaded': self.loaded_file_path is not None,
                'loaded_path': self.loaded_file_path}

    def on_window_close(self):
        """Handle window close events (X button, Alt+F4, Cancel buttons)."""
        # Set appropriate flags based on whether save was completed
        if not self.save_completed:
            self.was_cancelled = True

        self._notify_done(self._result())
        self.close_view()

    def _create_interface(self):
        """Create the save/load interface"""
        main_frame = ttk.Frame(self, style='Content.TFrame')
        main_frame.pack(fill='both', expand=True, padx=20, pady=20)

        # Title
        title_text = f"{'Save Game' if self.mode == 'save' else 'Load Game'}"
        title_label = ttk.Label(main_frame, text=title_text, style='Title.TLabel',
                               font=(self.app.FONT_FAMILY, 20, 'bold'))
        title_label.pack(pady=(0, 20))

        if self.mode == 'save':
            self._create_save_interface(main_frame)
        else:
            self._create_load_interface(main_frame)

    def _create_save_interface(self, parent):
        """Create enhanced save game interface"""
        # Create notebook for organized save interface
        save_notebook = ttk.Notebook(parent, style='TNotebook')
        save_notebook.pack(fill='both', expand=True)

        # Quick Save Tab
        quick_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(quick_tab, text="Quick Save")
        self._create_quick_save_tab(quick_tab)

        # Advanced Save Tab
        advanced_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(advanced_tab, text="Advanced Save")
        self._create_advanced_save_tab(advanced_tab)

        # Manage Saves Tab
        manage_tab = ttk.Frame(save_notebook, style='Content.TFrame')
        save_notebook.add(manage_tab, text="Manage Saves")
        self._create_manage_saves_tab(manage_tab)

    def _create_quick_save_tab(self, parent):
        """Create quick save interface"""
        # Game preview
        preview_frame = ttk.LabelFrame(parent, text="Current Game", style='Card.TLabelframe')
        preview_frame.pack(fill='x', padx=10, pady=10)

        preview_content = self._get_game_preview()
        preview_label = ttk.Label(preview_frame, text=preview_content,
                                 style='Card.TLabel', justify='left')
        preview_label.pack(padx=10, pady=10, anchor='w')

        # Quick save slots
        slots_frame = ttk.LabelFrame(parent, text="Quick Save Slots", style='Card.TLabelframe')
        slots_frame.pack(fill='both', expand=True, padx=10, pady=10)

        # Kept so _refresh_quick_save_slots can rebuild the slot rows
        # in place after a quick save, without rebuilding the whole tab.
        self._quick_slots_frame = slots_frame
        self._create_quick_save_slots(slots_frame)

        # Quick save buttons
        quick_buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        quick_buttons_frame.pack(fill='x', padx=10, pady=10)

        ttk.Button(quick_buttons_frame, text="Cancel",
                  command=self.on_window_close,
                  style='TButton').pack(side='right')

    def _create_advanced_save_tab(self, parent):
        """Create advanced save interface with full customization"""
        # Save naming section
        naming_frame = ttk.LabelFrame(parent, text="Save Details", style='Card.TLabelframe')
        naming_frame.pack(fill='x', padx=10, pady=10)

        # Save name with suggestions
        name_row = ttk.Frame(naming_frame, style='Content.TFrame')
        name_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(name_row, text="Save Name:", style='Content.TLabel').pack(side='left')

        self.save_name_var = tk.StringVar()
        name_entry = ttk.Entry(name_row, textvariable=self.save_name_var,
                              style='TEntry', width=30)
        name_entry.pack(side='left', padx=(10, 5))

        # Generate suggested names
        suggestions_btn = ttk.Button(name_row, text="Suggestions",
                                   command=self._show_name_suggestions,
                                   style='TButton')
        suggestions_btn.pack(side='left', padx=5)

        # Set default name
        self._set_default_save_name()

        # Save description
        desc_row = ttk.Frame(naming_frame, style='Content.TFrame')
        desc_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(desc_row, text="Description:", style='Content.TLabel').pack(anchor='w')

        self.description_text = tk.Text(desc_row, height=3, width=50, wrap='word',
                                       font=(self.app.FONT_FAMILY, 9))
        self.description_text.pack(fill='x', pady=(5, 0))

        # Save category/folder
        category_row = ttk.Frame(naming_frame, style='Content.TFrame')
        category_row.pack(fill='x', padx=10, pady=5)

        ttk.Label(category_row, text="Category:", style='Content.TLabel').pack(side='left')

        self.category_var = tk.StringVar()
        category_combo = ttk.Combobox(category_row, textvariable=self.category_var,
                                     values=self._get_save_categories(),
                                     style='TCombobox', width=20)
        category_combo.pack(side='left', padx=(10, 0))
        category_combo.set("General")

        # Save options
        options_frame = ttk.LabelFrame(parent, text="Save Options", style='Card.TLabelframe')
        options_frame.pack(fill='x', padx=10, pady=10)

        options_grid = ttk.Frame(options_frame, style='Content.TFrame')
        options_grid.pack(fill='x', padx=10, pady=10)

        self.compress_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Compress save file (recommended)",
                       variable=self.compress_var, style='TCheckbutton').grid(row=0, column=0, sticky='w')

        self.backup_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_grid, text="Create backup of existing save",
                       variable=self.backup_var, style='TCheckbutton').grid(row=1, column=0, sticky='w')

        self.auto_screenshot_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Save screenshot for preview",
                       variable=self.auto_screenshot_var, style='TCheckbutton').grid(row=0, column=1, sticky='w', padx=(20, 0))

        self.include_stats_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options_grid, text="Include detailed statistics",
                       variable=self.include_stats_var, style='TCheckbutton').grid(row=1, column=1, sticky='w', padx=(20, 0))

        # Save buttons
        buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        buttons_frame.pack(fill='x', padx=10, pady=10)

        save_btn = ttk.Button(buttons_frame, text="Save Game",
                             command=self._advanced_save_game,
                             style='Accent.TButton')
        save_btn.pack(side='left', padx=(0, 10))

        save_as_btn = ttk.Button(buttons_frame, text="Save As...",
                                command=self._save_as_dialog,
                                style='TButton')
        save_as_btn.pack(side='left', padx=(0, 10))

        cancel_btn = ttk.Button(buttons_frame, text="Cancel",
                               command=self.on_window_close,
                               style='TButton')
        cancel_btn.pack(side='right')

    def _create_manage_saves_tab(self, parent):
        """Create save file management interface"""
        # File operations toolbar
        toolbar_frame = ttk.Frame(parent, style='Content.TFrame')
        toolbar_frame.pack(fill='x', padx=10, pady=10)

        ttk.Button(toolbar_frame, text="Open Save Folder",
                  command=self._open_save_folder, style='TButton').pack(side='left', padx=(0, 5))

        ttk.Button(toolbar_frame, text="Export Save",
                  command=self._export_save, style='TButton').pack(side='left', padx=5)

        ttk.Button(toolbar_frame, text="Import Save",
                  command=self._import_save, style='TButton').pack(side='left', padx=5)

        ttk.Button(toolbar_frame, text="Delete Selected",
                  command=self._delete_selected_save, style='TButton').pack(side='left', padx=5)

        # Enhanced file list with more details
        self._create_enhanced_file_list(parent, "Save File Manager")

    def _create_quick_save_slots(self, parent):
        """Create quick save slots interface"""
        slots_info = self._get_quick_save_slots()

        for i in range(6):  # 6 quick save slots
            slot_frame = ttk.Frame(parent, style='Content.TFrame')
            slot_frame.pack(fill='x', padx=10, pady=5)

            slot_info = slots_info.get(f"slot_{i+1}", {})

            # Slot number
            slot_label = ttk.Label(slot_frame, text=f"Slot {i+1}:",
                                  style='Content.TLabel', width=8)
            slot_label.pack(side='left')

            if slot_info:
                # Existing save
                info_text = f"{slot_info['name']} - {slot_info['date']} - {slot_info['team']}"
                info_label = ttk.Label(slot_frame, text=info_text,
                                      style='Content.TLabel', width=50)
                info_label.pack(side='left', padx=(5, 0))

                ttk.Button(slot_frame, text="Overwrite",
                          command=lambda s=i+1: self._quick_save_to_slot(s),
                          style='TButton').pack(side='right', padx=(0, 5))

                ttk.Button(slot_frame, text="Load",
                          command=lambda s=i+1: self._quick_load_from_slot(s),
                          style='TButton').pack(side='right', padx=5)
            else:
                # Empty slot
                empty_label = ttk.Label(slot_frame, text="<Empty Slot>",
                                       style='Content.TLabel', foreground='gray')
                empty_label.pack(side='left', padx=(5, 0))

                ttk.Button(slot_frame, text="Save Here",
                          command=lambda s=i+1: self._quick_save_to_slot(s),
                          style='TButton').pack(side='right')

    def _create_enhanced_file_list(self, parent, title):
        """Create enhanced file list with more details"""
        list_frame = ttk.LabelFrame(parent, text=title, style='Card.TLabelframe')
        list_frame.pack(fill='both', expand=True, padx=10, pady=10)

        # Enhanced columns with more information
        columns = {
            'filename': ('File Name', 180),
            'description': ('Description', 200),
            'team': ('Team', 120),
            'date': ('Game Date', 100),
            'size': ('Size', 80),
            'modified': ('Last Modified', 130),
            'category': ('Category', 80),
            'type': ('Type', 80),
            'filepath': ('', 0)  # Hidden column for storing file paths
        }

        self.file_tree = ttk.Treeview(list_frame, columns=list(columns.keys()),
                                     show='headings', height=12)

        for col_id, (header, width) in columns.items():
            self.file_tree.heading(col_id, text=header, command=lambda c=col_id: self._sort_files(c))
            self.file_tree.column(col_id, width=width, anchor='w')

        # Scrollbars
        v_scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=self.file_tree.yview)
        h_scrollbar = ttk.Scrollbar(list_frame, orient='horizontal', command=self.file_tree.xview)
        self.file_tree.configure(yscrollcommand=v_scrollbar.set, xscrollcommand=h_scrollbar.set)

        self.file_tree.grid(row=0, column=0, sticky='nsew', padx=10, pady=10)
        v_scrollbar.grid(row=0, column=1, sticky='ns', pady=10)
        h_scrollbar.grid(row=1, column=0, sticky='ew', padx=10)

        list_frame.grid_rowconfigure(0, weight=1)
        list_frame.grid_columnconfigure(0, weight=1)

        # Context menu for file operations
        self._create_file_context_menu()

        # Bind selection event
        self.file_tree.bind('<<TreeviewSelect>>', self._on_enhanced_file_select)
        self.file_tree.bind('<Double-1>', self._on_file_double_click)
        self.file_tree.bind('<Button-3>', self._show_file_context_menu)

    def _create_load_interface(self, parent):
        """Create load game interface"""
        # Load instructions
        instruction_label = ttk.Label(parent,
                                    text="Select a save file to load:",
                                    style='Content.TLabel')
        instruction_label.pack(pady=(0, 10))

        # File list (enhanced: has the filepath column _refresh_file_list needs)
        self._create_enhanced_file_list(parent, "Available Save Files")

        # Load buttons
        load_buttons_frame = ttk.Frame(parent, style='Content.TFrame')
        load_buttons_frame.pack(fill='x', pady=(10, 0))

        self.load_btn = ttk.Button(load_buttons_frame, text="Load Selected Game",
                                  command=self._load_game, style='Accent.TButton',
                                  state='disabled')
        self.load_btn.pack(side='left')

        cancel_btn = ttk.Button(load_buttons_frame, text="Cancel",
                               command=self.on_window_close,
                               style='TButton')
        cancel_btn.pack(side='right')

    def _create_file_list(self, parent, title):
        """Create the file list display"""
        list_frame = ttk.LabelFrame(parent, text=title, style='Card.TLabelframe')
        list_frame.pack(fill='both', expand=True, pady=(10, 0))

        # Create treeview for file list
        columns = {
            'filename': ('File Name', 200),
            'size': ('Size', 80),
            'modified': ('Last Modified', 150),
            'type': ('Type', 80)
        }

        self.file_tree = ttk.Treeview(list_frame, columns=list(columns.keys()),
                                     show='headings', height=15)

        for col_id, (header, width) in columns.items():
            self.file_tree.heading(col_id, text=header)
            self.file_tree.column(col_id, width=width, anchor='w')

        # Scrollbar for file list
        scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=scrollbar.set)

        self.file_tree.pack(side='left', fill='both', expand=True, padx=(10, 0), pady=10)
        scrollbar.pack(side='right', fill='y', pady=10)

        # Bind selection event for load mode
        if self.mode == 'load':
            self.file_tree.bind('<<TreeviewSelect>>', self._on_file_select)
            self.file_tree.bind('<Double-1>', self._on_file_double_click)

    def _refresh_file_list(self):
        """Refresh the list of save files with enhanced information"""
        # Clear existing items
        for item in self.file_tree.get_children():
            self.file_tree.delete(item)

        # Get save files with enhanced metadata
        save_files = self.save_manager.get_save_files()

        for save_file in save_files:
            filename = save_file['filename']
            description = save_file.get('description', '')[:50] + ('...' if len(save_file.get('description', '')) > 50 else '')
            team = save_file.get('team', 'Unknown')
            game_date = save_file.get('game_date', 'Unknown')
            if game_date != 'Unknown' and len(game_date) > 10:
                try:
                    game_date = game_date[:10]  # Show just the date part
                except:
                    pass

            size_mb = round(save_file['size'] / (1024 * 1024), 2)
            modified = save_file['modified'].strftime("%m/%d %H:%M")
            category = save_file.get('category', 'General')
            file_type = "Autosave" if save_file['is_autosave'] else "Manual"

            values = (filename, description, team, game_date, f"{size_mb} MB", modified, category, file_type)

            item_id = self.file_tree.insert('', 'end', values=values)
            # Store full file info as item data
            self.file_tree.set(item_id, 'filepath', save_file['filepath'])

    def _on_file_select(self, event):
        """Handle file selection in load mode"""
        if self.mode == 'load':
            selection = self.file_tree.selection()
            self.load_btn.config(state='normal' if selection else 'disabled')

    def _on_file_double_click(self, event):
        """Handle double-click on file in load mode"""
        if self.mode == 'load':
            self._load_game()
    def _save_game(self):
        """Save the current game using basic interface"""
        save_name = self.save_name_var.get().strip()
        if not save_name:
            self._show_banner("Please enter a save name", "error")
            return

        # Add .hm extension if not present
        if not save_name.endswith('.hm'):
            save_name += '.hm'

        # Check if file already exists
        filepath = os.path.join(self.save_manager.save_directory, save_name)
        if os.path.exists(filepath):
            self._ask_confirm(f"Save file '{save_name}' already exists. Overwrite?",
                              lambda: self._do_save_game(save_name))
            return
        self._do_save_game(save_name)

    def _do_save_game(self, save_name):
        """Perform the actual save (after overwrite confirmation)."""
        # Perform save
        success = self.save_manager.save_game(save_name, self.compress_var.get())

        if success:
            self._show_banner(f"Game saved successfully as '{save_name}'", "ok")
            self._refresh_file_list()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to save game", "error")

    def _advanced_save_game(self):
        """Save game with advanced options"""
        save_name = self.save_name_var.get().strip()
        if not save_name:
            self._show_banner("Please enter a save name", "error")
            return

        # Add .hm extension if not present
        if not save_name.endswith('.hm'):
            save_name += '.hm'

        # Create category folder if needed
        category = self.category_var.get().strip()
        if category and category != "General":
            category_dir = os.path.join(self.save_manager.save_directory, category)
            if not os.path.exists(category_dir):
                os.makedirs(category_dir)
            filepath = os.path.join(category_dir, save_name)
        else:
            filepath = os.path.join(self.save_manager.save_directory, save_name)

        # Check if file already exists and handle backup
        if os.path.exists(filepath):
            if self.backup_var.get():
                backup_name = f"{save_name}.backup"
                backup_path = os.path.join(os.path.dirname(filepath), backup_name)
                try:
                    import shutil
                    shutil.copy2(filepath, backup_path)
                    print(f"Backup created: {backup_path}")
                except Exception as e:
                    print(f"Failed to create backup: {e}")

            result = None
            self._ask_confirm(f"Save file '{save_name}' already exists. Overwrite?",
                              lambda: self._do_advanced_save(save_name, filepath, category))
            return

        self._do_advanced_save(save_name, filepath, category)

    def _do_advanced_save(self, save_name, filepath, category):
        """Perform the advanced save (after overwrite confirmation)."""
        # Prepare enhanced save data
        enhanced_data = {
            'description': self.description_text.get('1.0', 'end-1c').strip(),
            'category': category,
            'include_stats': self.include_stats_var.get(),
            'screenshot': self.auto_screenshot_var.get()
        }

        # Perform enhanced save
        success = self.save_manager.save_enhanced_game(save_name,
                                                      self.compress_var.get(),
                                                      enhanced_data,
                                                      filepath)

        if success:
            self._show_banner(f"Game saved successfully as '{save_name}'", "ok")
            self._refresh_file_list()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to save game", "error")

    def _save_as_dialog(self):
        """Open save as dialog"""
        from tkinter import filedialog

        filename = filedialog.asksaveasfilename(
            title="Save Game As...",
            defaultextension=".hm",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")],
            initialdir=self.save_manager.save_directory
        )

        if filename:
            # Extract just the filename for the entry
            import os
            base_name = os.path.basename(filename)
            self.save_name_var.set(base_name.replace('.hm', ''))
            self._advanced_save_game()

    def _quick_save_to_slot(self, slot_number):
        """Save to a quick save slot"""
        slot_name = f"QuickSave_Slot_{slot_number}"

        # Create quick save data
        enhanced_data = {
            'description': f"Quick Save Slot {slot_number}",
            'category': 'QuickSaves',
            'include_stats': True,
            'screenshot': False,
            'slot_number': slot_number
        }

        # Ensure QuickSaves directory exists
        quick_saves_dir = os.path.join(self.save_manager.save_directory, "QuickSaves")
        if not os.path.exists(quick_saves_dir):
            os.makedirs(quick_saves_dir)

        filepath = os.path.join(quick_saves_dir, f"{slot_name}.hm")

        success = self.save_manager.save_enhanced_game(slot_name + ".hm", True, enhanced_data, filepath)

        if success:
            self._show_banner(f"Game saved to Quick Save Slot {slot_number}", "ok")
            self._refresh_quick_save_slots()
            self.save_completed = True  # Flag for exit handling
            self.app.on_game_saved()
            # Close the view after successful quick save
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner(f"Failed to save to slot {slot_number}", "error")

    def _quick_load_from_slot(self, slot_number):
        """Load from a quick save slot"""
        slot_name = f"QuickSave_Slot_{slot_number}.hm"
        filepath = os.path.join(self.save_manager.save_directory, "QuickSaves", slot_name)

        if os.path.exists(filepath):
            self.save_manager.load_game(filepath)
        else:
            self._show_banner(f"Quick Save Slot {slot_number} is empty", "error")

    def _get_game_preview(self):
        """Get current game state preview"""
        try:
            preview_lines = []

            if hasattr(self.app, 'user_team') and self.app.user_team:
                preview_lines.append(f"Team: {self.app.user_team.team_name}")

                # Add roster info
                roster_count = len(getattr(self.app.user_team, 'roster', []))
                preview_lines.append(f"Roster Size: {roster_count} players")

            if hasattr(self.app, 'current_date'):
                preview_lines.append(f"Current Date: {self.app.current_date}")

            if hasattr(self.app, 'league') and self.app.league:
                preview_lines.append(f"Season: {getattr(self.app.league, 'season_year', 'Unknown')}")

            # Add record if available
            if hasattr(self.app, 'user_team') and self.app.user_team:
                wins = getattr(self.app.user_team, 'wins', 0)
                losses = getattr(self.app.user_team, 'losses', 0)
                preview_lines.append(f"Record: {wins}-{losses}")

            return "\n".join(preview_lines) if preview_lines else "Game information not available"

        except Exception as e:
            return f"Error getting game preview: {str(e)}"

    def _set_default_save_name(self):
        """Set a smart default save name"""
        suggestions = self._generate_name_suggestions()
        if suggestions:
            self.save_name_var.set(suggestions[0])
        else:
            # Fallback to timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.save_name_var.set(f"HockeyManager_{timestamp}")

    def _generate_name_suggestions(self):
        """Generate smart save name suggestions"""
        suggestions = []

        try:
            # Base info
            team_name = "HockeyManager"
            if hasattr(self.app, 'user_team') and self.app.user_team:
                team_name = self.app.user_team.team_name.replace(" ", "_")

            # Date info
            now = datetime.now()
            date_str = now.strftime("%Y%m%d")
            time_str = now.strftime("%H%M")

            # Game date if available
            game_date_str = ""
            if hasattr(self.app, 'current_date'):
                game_date_str = self.app.current_date.strftime("%m_%d")

            # Season info
            season_str = ""
            if hasattr(self.app, 'league') and self.app.league:
                season_str = f"_{getattr(self.app.league, 'season_year', '')}"

            # Generate suggestions
            suggestions.extend([
                f"{team_name}_{date_str}_{time_str}",
                f"{team_name}_Season{season_str}_{game_date_str}" if season_str and game_date_str else f"{team_name}_{date_str}",
                f"{team_name}_Backup_{date_str}",
                f"{team_name}_Milestone_{date_str}",
                f"Save_{team_name}_{now.strftime('%b%d')}"
            ])

            # Filter out empty suggestions
            suggestions = [s for s in suggestions if s and not s.endswith('_')]

        except Exception as e:
            print(f"Error generating suggestions: {e}")
            suggestions = [f"HockeyManager_{datetime.now().strftime('%Y%m%d_%H%M%S')}"]

        return suggestions[:5]  # Return top 5 suggestions

    def _show_name_suggestions(self):
        """Show save name suggestions dialog"""
        suggestions = self._generate_name_suggestions()

        # Create suggestion window
        suggestion_window = InGamePopup(self)
        suggestion_window.title("Save Name Suggestions")
        suggestion_window.geometry("400x300")
        suggestion_window.configure(background=self.app.BG_COLOR)

        ttk.Label(suggestion_window, text="Choose a save name:",
                 style='Content.TLabel').pack(pady=10)

        # Suggestions listbox
        listbox_frame = ttk.Frame(suggestion_window, style='Content.TFrame')
        listbox_frame.pack(fill='both', expand=True, padx=20, pady=10)

        suggestions_listbox = tk.Listbox(listbox_frame, height=10,
                                        font=(self.app.FONT_FAMILY, 10))
        suggestions_listbox.pack(fill='both', expand=True)

        for suggestion in suggestions:
            suggestions_listbox.insert('end', suggestion)

        # Buttons
        button_frame = ttk.Frame(suggestion_window, style='Content.TFrame')
        button_frame.pack(pady=10)

        def use_selected():
            selection = suggestions_listbox.curselection()
            if selection:
                self.save_name_var.set(suggestions[selection[0]])
            suggestion_window.destroy()

        ttk.Button(button_frame, text="Use Selected", command=use_selected,
                  style='Accent.TButton').pack(side='left', padx=5)
        ttk.Button(button_frame, text="Cancel", command=suggestion_window.destroy,
                  style='TButton').pack(side='left', padx=5)

        # Select first suggestion by default
        if suggestions:
            suggestions_listbox.selection_set(0)

    def _get_save_categories(self):
        """Get list of save categories"""
        categories = ["General", "Milestones", "Backups", "Experiments", "Seasons"]

        # Add existing categories from save directory
        try:
            save_dir = self.save_manager.save_directory
            if os.path.exists(save_dir):
                for item in os.listdir(save_dir):
                    item_path = os.path.join(save_dir, item)
                    if os.path.isdir(item_path) and item not in categories:
                        categories.append(item)
        except Exception as e:
            print(f"Error reading categories: {e}")

        return sorted(categories)

    def _get_quick_save_slots(self):
        """Get information about quick save slots"""
        slots = {}
        quick_saves_dir = os.path.join(self.save_manager.save_directory, "QuickSaves")

        if os.path.exists(quick_saves_dir):
            for i in range(1, 7):  # Slots 1-6
                slot_file = f"QuickSave_Slot_{i}.hm"
                slot_path = os.path.join(quick_saves_dir, slot_file)

                if os.path.exists(slot_path):
                    try:
                        # Get file info
                        stat = os.stat(slot_path)
                        modified = datetime.fromtimestamp(stat.st_mtime)

                        # Try to get save data for more info
                        save_data = self.save_manager._load_save_metadata(slot_path)
                        team_name = save_data.get('user_team', 'Unknown') if save_data else 'Unknown'

                        slots[f"slot_{i}"] = {
                            'name': f"Quick Save {i}",
                            'date': modified.strftime("%m/%d %H:%M"),
                            'team': team_name,
                            'filepath': slot_path
                        }
                    except Exception as e:
                        print(f"Error reading slot {i}: {e}")

        return slots

    def _refresh_quick_save_slots(self):
        """Refresh the quick save slots display in place.

        Rebuilds the slot rows inside the existing slots frame so the
        Quick Save tab shows a just-written slot immediately, without
        rebuilding the whole view.
        """
        frame = getattr(self, '_quick_slots_frame', None)
        if frame is None:
            return
        try:
            if not frame.winfo_exists():
                return
            for child in frame.winfo_children():
                child.destroy()
        except Exception:
            return
        try:
            self._create_quick_save_slots(frame)
        except Exception as e:
            print(f"Error refreshing quick save slots: {e}")

    def _open_save_folder(self):
        """Open the saves folder in file explorer"""
        import subprocess
        import os

        save_dir = self.save_manager.save_directory
        if os.path.exists(save_dir):
            try:
                # Windows
                if os.name == 'nt':
                    subprocess.run(['explorer', save_dir])
                # macOS
                elif os.name == 'posix' and 'darwin' in os.uname().sysname.lower():
                    subprocess.run(['open', save_dir])
                # Linux
                else:
                    subprocess.run(['xdg-open', save_dir])
            except Exception as e:
                self._show_banner(f"Could not open save folder: {e}", "error")
        else:
            self._show_banner("Save folder does not exist", "error")

    def _export_save(self):
        """Export selected save file"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to export", "warn")
            return

        # Get selected file path
        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')

        # Ask for export location
        from tkinter import filedialog
        export_path = filedialog.asksaveasfilename(
            title="Export Save File",
            defaultextension=".hm",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")]
        )

        if export_path:
            try:
                import shutil
                shutil.copy2(filepath, export_path)
                self._show_banner(f"Save file exported to:\n{export_path}", "ok")
            except Exception as e:
                self._show_banner(f"Failed to export save file:\n{str(e)}", "error")

    def _import_save(self):
        """Import a save file"""
        from tkinter import filedialog

        import_path = filedialog.askopenfilename(
            title="Import Save File",
            filetypes=[("Hockey Manager Save", "*.hm"), ("All Files", "*.*")]
        )

        if import_path:
            try:
                import shutil
                import os

                # Get destination path
                filename = os.path.basename(import_path)
                dest_path = os.path.join(self.save_manager.save_directory, filename)

                # Check if file already exists
                if os.path.exists(dest_path):
                    self._ask_confirm(f"A save file named '{filename}' already exists. Overwrite?",
                                      lambda: self._do_import_file(import_path, dest_path))
                    return

                self._do_import_file(import_path, dest_path)

            except Exception as e:
                self._show_banner(f"Failed to import save file:\n{str(e)}", "error")

    def _do_import_file(self, import_path, dest_path):
        """Copy the import file (after overwrite confirmation)."""
        import shutil
        shutil.copy2(import_path, dest_path)
        self._show_banner("Save file imported successfully", "ok")
        self._refresh_file_list()

    def _delete_selected_save(self):
        """Delete selected save file"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to delete", "warn")
            return

        # Get selected file info
        item = selection[0]
        filename = self.file_tree.set(item, 'filename')
        filepath = self.file_tree.set(item, 'filepath')

        # Confirm deletion
        self._ask_confirm(f"Are you sure you want to delete '{filename}'?\n\nThis action cannot be undone.",
                          lambda: self._do_delete_save(filepath, filename))

    def _do_delete_save(self, filepath, filename):
        """Delete the save file (after confirmation)."""
        try:
            os.remove(filepath)
            self._show_banner(f"Save file '{filename}' has been deleted", "ok")
            self._refresh_file_list()
        except Exception as e:
            self._show_banner(f"Failed to delete save file:\n{str(e)}", "error")

    def _sort_files(self, column):
        """Sort the Manage-Saves file list by the clicked column.

        Clicking the same header again reverses the order. Size and
        Last Modified sort numerically/chronologically; everything else
        sorts case-insensitively as text.
        """
        if column == 'filepath':
            return  # hidden bookkeeping column, nothing to sort
        reverse = (getattr(self, '_sort_column', None) == column
                   and not getattr(self, '_sort_reverse', False))
        self._sort_column = column
        self._sort_reverse = reverse

        def _key(item):
            raw = self.file_tree.set(item, column)
            if column == 'size':
                try:
                    return float(str(raw).split()[0])
                except (ValueError, IndexError):
                    return 0.0
            if column == 'modified':
                for fmt in ("%m/%d %H:%M", "%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M"):
                    try:
                        from datetime import datetime
                        return datetime.strptime(str(raw).strip(), fmt)
                    except (ValueError, TypeError):
                        continue
                return str(raw)
            return str(raw).lower()

        items = list(self.file_tree.get_children(''))
        try:
            items.sort(key=_key, reverse=reverse)
        except Exception:
            return
        for index, item in enumerate(items):
            self.file_tree.move(item, '', index)
        # Keep the header honest about the current direction.
        for col_id in self.file_tree['columns']:
            try:
                base = {'filename': 'File Name', 'description': 'Description',
                        'team': 'Team', 'date': 'Game Date', 'size': 'Size',
                        'modified': 'Last Modified', 'category': 'Category',
                        'type': 'Type'}.get(col_id, '')
                arrow = ''
                if col_id == column:
                    arrow = ' \u25bc' if reverse else ' \u25b2'
                self.file_tree.heading(col_id, text=f"{base}{arrow}")
            except Exception:
                continue

    def _create_file_context_menu(self):
        """Create context menu for file operations"""
        self.context_menu = tk.Menu(self, tearoff=0)
        self.context_menu.add_command(label="Load", command=self._context_load_file)
        self.context_menu.add_command(label="Rename", command=self._context_rename_file)
        self.context_menu.add_command(label="Export", command=self._export_save)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="Delete", command=self._delete_selected_save)
        self.context_menu.add_command(label="Properties", command=self._show_file_properties)

    def _show_file_context_menu(self, event):
        """Show context menu for file operations"""
        try:
            self.context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.context_menu.grab_release()

    def _context_load_file(self):
        """Load file from context menu"""
        if hasattr(self, '_load_game'):
            self._load_game()

    def _context_rename_file(self):
        """Rename file from context menu"""
        selection = self.file_tree.selection()
        if not selection:
            return

        # Get current filename
        item = selection[0]
        current_name = self.file_tree.set(item, 'filename')
        current_path = self.file_tree.set(item, 'filepath')

        # Gating T2-Phase 3: non-modal prompt; dismiss = keep the name.
        # The answer survives save/load via the resolver (filepath in
        # resolver_args); the draft survives navigation in the session.
        from popup_system import prompt_card, cards_available

        def _do_rename(new_name):
            if not new_name or not str(new_name).strip():
                return
            new_name = str(new_name).strip()
            if not new_name.endswith('.hm'):
                new_name += '.hm'
            new_path = os.path.join(os.path.dirname(current_path), new_name)
            try:
                os.rename(current_path, new_path)
                self._show_banner(f"File renamed to '{new_name}'", "ok")
                self._refresh_file_list()
            except Exception as e:
                self._show_banner(f"Failed to rename file:\n{str(e)}", "error")

        if not cards_available(self):
            # Headless: legacy blocking prompt, identical semantics.
            new_name = simpledialog.askstring(
                "Rename File",
                f"Enter new name for '{current_name}':",
                initialvalue=current_name.replace('.hm', ''))
            _do_rename(new_name)
            return

        prompt_card(
            self, "Rename File",
            f"Enter new name for '{current_name}':",
            on_answer=_do_rename,
            initial=current_name.replace('.hm', ''),
            session_id="rename_file", dialog_id="rename_file_card",
            resolver="rename_file_answer",
            resolver_args={"filepath": current_path})

    def _show_file_properties(self):
        """Show detailed properties of selected file"""
        selection = self.file_tree.selection()
        if not selection:
            return

        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')

        # Load save metadata
        try:
            save_data = self.save_manager._load_save_metadata(filepath)
            if save_data:
                self._show_save_properties_dialog(save_data, filepath)
            else:
                self._show_banner("Could not read save file properties", "error")
        except Exception as e:
            self._show_banner(f"Failed to read file properties:\n{str(e)}", "error")

    def _show_save_properties_dialog(self, save_data, filepath):
        """Show save file properties in a dialog"""
        # Create properties window
        props_window = InGamePopup(self)
        props_window.title("Save File Properties")
        props_window.geometry("500x400")
        props_window.configure(background=self.app.BG_COLOR)

        # Create scrollable text widget to show properties
        text_frame = ttk.Frame(props_window, style='Content.TFrame')
        text_frame.pack(fill='both', expand=True, padx=20, pady=20)

        text_widget = tk.Text(text_frame, wrap='word',
                             font=(self.app.FONT_FAMILY, 10))
        scrollbar = ttk.Scrollbar(text_frame, orient='vertical', command=text_widget.yview)
        text_widget.configure(yscrollcommand=scrollbar.set)

        text_widget.pack(side='left', fill='both', expand=True)
        scrollbar.pack(side='right', fill='y')

        # Format properties text
        props_text = self._format_save_properties(save_data, filepath)
        text_widget.insert('1.0', props_text)
        text_widget.config(state='disabled')

        # Close button
        ttk.Button(props_window, text="Close", command=props_window.destroy,
                  style='TButton').pack(pady=10)

    def _format_save_properties(self, save_data, filepath):
        """Format save data into readable properties text"""
        lines = []
        lines.append("=== SAVE FILE PROPERTIES ===\n")

        # File info
        lines.append(f"File Path: {filepath}")

        if os.path.exists(filepath):
            stat = os.stat(filepath)
            lines.append(f"File Size: {round(stat.st_size / (1024 * 1024), 2)} MB")
            lines.append(f"Created: {datetime.fromtimestamp(stat.st_ctime).strftime('%Y-%m-%d %H:%M:%S')}")
            lines.append(f"Modified: {datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')}")

        lines.append("")

        # Save data info
        lines.append("=== GAME DATA ===")
        lines.append(f"Save Version: {save_data.get('version', 'Unknown')}")
        lines.append(f"Saved On: {save_data.get('timestamp', 'Unknown')}")
        lines.append(f"User Team: {save_data.get('user_team', 'Unknown')}")
        lines.append(f"Season Year: {save_data.get('season_year', 'Unknown')}")
        lines.append(f"Game Date: {save_data.get('game_date', 'Unknown')}")

        # Enhanced data if available
        if 'enhanced_data' in save_data:
            enhanced = save_data['enhanced_data']
            lines.append("")
            lines.append("=== SAVE DETAILS ===")
            lines.append(f"Description: {enhanced.get('description', 'None')}")
            lines.append(f"Category: {enhanced.get('category', 'General')}")
            lines.append(f"Include Stats: {enhanced.get('include_stats', True)}")

        return "\n".join(lines)

    def _on_enhanced_file_select(self, event):
        """Handle enhanced file selection"""
        if hasattr(self, 'load_btn'):
            selection = self.file_tree.selection()
            self.load_btn.config(state='normal' if selection else 'disabled')

    def _load_game(self):
        """Load the selected game"""
        selection = self.file_tree.selection()
        if not selection:
            self._show_banner("Please select a save file to load", "error")
            return

        # Get selected file path
        item = selection[0]
        filepath = self.file_tree.set(item, 'filepath')
        filename = self.file_tree.item(item)['values'][0]

        # Confirm load
        self._ask_confirm(f"Load game from '{filename}'?\n\nThis will replace your current game progress.",
                          lambda: self._do_load_game(filepath))
        return

    def _do_load_game(self, filepath):
        """Perform the load (after confirmation)."""
        # Perform load
        success = self.save_manager.load_game(filepath)

        if success:
            # Store loaded file path for main menu integration
            self.loaded_file_path = filepath
            # Notify parent if it has the callback
            if hasattr(self.app, 'on_game_loaded'):
                self.app.on_game_loaded()
            # Close the view after successful load
            self._notify_done(self._result())
            self.close_view()
        else:
            self._show_banner("Failed to load game", "error")


class SaveLoadWindow(InGamePopup):
    """Popup wrapper around SaveLoadView (backward compatibility).

    Keeps the old modal semantics so existing wait_window() call sites
    keep working until they are converted to the on_done pattern.
    """

    def __init__(self, parent, mode='save'):
        super().__init__(parent, modal=True)
        self.title(f"{'Save' if mode == 'save' else 'Load'} Game")
        app = (getattr(parent, 'app', None)
               or getattr(parent, 'parent', None) or parent)
        self._view = SaveLoadView(self, app=app, mode=mode)
        self._view._close_screen = self.destroy
        self._view.pack(fill="both", expand=True)
        try:
            self.protocol("WM_DELETE_WINDOW", self._view.on_window_close)
        except Exception:
            pass

    def __getattr__(self, name):
        view = self.__dict__.get("_view")
        if view is not None:
            try:
                return getattr(view, name)
            except AttributeError:
                pass
        return InGamePopup.__getattr__(self, name)



def test_save_system():
    """Test the save/load system"""
    try:
        # Create a dummy game manager for testing
        class DummyGameManager:
            def __init__(self):
                from game_classes import League, Team, Player, PlayerPosition
                
                # Create test data
                self.league = League(league_name="Test League", season_year=2024)
                
                # Clear default teams and add our test team
                self.league.teams.clear()
                
                team = Team("Test Team", "Test City", "Test Division", "Test Conference")
                player = Player("Test", "Player", 25, PlayerPosition.CENTER)
                team.roster = [player]
                self.league.teams.append(team)
                
                self.user_team = team
                self.current_date = date.today()
                self.game_results = []
                self.settings = {"test_setting": True}
        
        game_manager = DummyGameManager()
        save_manager = GameSaveManager(game_manager)
        
        # Test save
        print("Testing save...")
        success = save_manager.save_game("test_save.hm")
        print(f"Save test {'passed' if success else 'failed'}")
        
        # Test load
        print("Testing load...")
        success = save_manager.load_game(os.path.join(save_manager.save_directory, "test_save.hm"))
        print(f"Load test {'passed' if success else 'failed'}")
        
        print("Save/Load system test completed!")
        
    except Exception as e:
        print(f"Save/Load system test failed: {e}")


if __name__ == "__main__":
    test_save_system()
