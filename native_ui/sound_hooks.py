"""Native sound hooks (ops/feel lane): one door from UI events to audio.

The procedural SoundEngine (pbp_sound.py: goal horn, crowd, whistle)
existed but only the legacy Tk visual sim called it -- the native
Watch screen was silent, and Settings' enable_sounds/sound_volume
were dead options in native (no tab, no reader). This module wires
both: every cue checks settings.json notifications.enable_sounds /
sound_volume (Settings > Sound) and plays through a lazily-built
SoundEngine. Best-effort by design: no audio backend (headless,
missing player) = silent no-op, never raises into the GUI, never
blocks (SoundEngine plays on daemon threads).

Cues: goal (horn+crowd), big_save / crowd, whistle, confirm
(short chirp: draft pick, trade accepted), cup (horn+crowd+whistles
fanfare: Stanley Cup / awards reveal).
"""
import json
import os

_engine = None
_engine_key = None

_VOLUME = {"low": 0.35, "medium": 0.7, "high": 1.0}


def _settings():
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(os.path.dirname(here), "settings.json")
    try:
        with open(path) as f:
            raw = json.load(f)
        return (raw or {}).get("notifications") or {}
    except Exception:
        return {}


def sound_enabled():
    return bool(_settings().get("enable_sounds", True))


def sound_volume():
    """Gain 0..1 from the Low/Medium/High setting (default Medium)."""
    v = str(_settings().get("sound_volume", "Medium")).lower()
    return _VOLUME.get(v, 0.7)


def _get_engine():
    global _engine, _engine_key
    key = (sound_enabled(), sound_volume())
    if _engine is not None and _engine_key == key:
        return _engine
    try:
        from pbp_sound import SoundEngine
        _engine = SoundEngine(enabled=key[0], volume=key[1])
        if key[0]:
            _engine.prewarm()
    except Exception:
        _engine = None
    _engine_key = key
    return _engine


def play(cue):
    """Fire a cue by name. Returns True if handed to a backend."""
    try:
        if not sound_enabled():
            return False
        eng = _get_engine()
        if eng is None or not eng.available:
            return False
        fn = {
            "goal": eng.goal_horn,
            "big_save": eng.crowd_swell,
            "crowd": eng.crowd_swell,
            "whistle": eng.whistle,
            "confirm": eng.confirm,
            "cup": eng.cup_fanfare,
        }.get(str(cue))
        if fn is None:
            return False
        fn()
        return True
    except Exception:
        return False
