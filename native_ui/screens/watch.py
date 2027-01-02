"""Watch screen: live game viewer with a Qt rink visualizer.

Ported from web_ui/screens/watch.py + web_ui/templates/watch.html
(+ web_ui/static/js/watch.js / watch_modes.js / watch_present.js).

The web's HTML5 canvas was UNFINISHED upstream, so this does NOT port the
canvas -- it builds a functional Qt version instead: a QGraphicsView rink
with player dots driven by the authoritative SpatialHockeySim on a background
thread, plus Text (play-by-play feed), Chart (shot chart) and Box (live
box score) modes.

No Flask/HTTP: the sim's pbp_listeners feed a thread-safe queue drained
by a QTimer on the GUI thread. When the sim finishes, the game is flagged
as watched (so day-advance doesn't re-sim it) and the result is recorded
so the replay screen and box-score dialog can find it.
"""
import math
import queue
import threading
import time
from collections import deque
from datetime import date, datetime

from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QComboBox,
    QTabWidget, QTextBrowser, QProgressBar,
    QGraphicsView, QGraphicsScene, QGraphicsEllipseItem,
    QGraphicsRectItem, QGraphicsTextItem, QTableWidget,
    QTableWidgetItem, QHeaderView,
    QScrollArea, QWidget, QVBoxLayout, QFrame,
)
from PySide6.QtCore import Qt, QObject, QTimer, QRectF, Signal
from PySide6.QtGui import (QBrush, QPen, QPainter, QPainterPath, QKeySequence,
                           QShortcut)
from native_ui.skin import QColor, plain

from .base import BaseScreen, clear_layout
from ..dialogs.boxscore import BoxscoreDialog
from native_ui.safe import safe_call
from native_ui.watch_ledger import WatchLedger, reconcile as _ledger_reconcile, stat_line as _stat_line
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ----------------------------------------------------------------------
# Helpers (ported from web_ui/screens/watch.py, Flask removed)
# ----------------------------------------------------------------------

RINK_L, RINK_W = 200.0, 85.0
_EVENTS_CAP = 8000

_HIGHLIGHT_TYPES = {"goal", "hit", "penalty", "fight", "milestone",
                    "goalie_pulled", "icing", "offside", "penalty_shot"}
# Pacing (web _PACE parity): seconds of held "beat" per event type.
_PACE = {"goal": 2.0, "fight": 2.0, "penalty": 1.2, "period_end": 1.5,
         "period_start": 1.0, "milestone": 1.0}
# Beta11 lane G presentation pacing. The old pump drained 40 events per
# 100ms and rendered the physics frame at the latest fed t: presentation
# rate was whatever the sim thread + GUI blockage allowed (measured
# 0.25fps effective in live footage, frozen chunks 2.4-4.7s, clock
# jumping 15-85 game-s per wall-s). A presentation clock replaced it.
#
# Beta12 lane A (Caleb beta11 footage: "The animations dont keep up with
# the commentary. Every player and puck seems to be moving in slow
# motion"): beta11's uniform 6 game-s/wall-s clock raced commentary
# (61% of line gaps <0.2 wall-s, 59% of lines before the previous
# visual completed -- qa_beta12_laneA) while engine motion caps were
# ~half real hockey speed in game-time (median skater 2.0 ft/game-s).
# Now: engine speeds are real hockey speeds (visualizer_engine
# calibration), the base clock is PRESENT_RATE game-s/wall-s at 1x,
# and PresentationSync time-warps it -- slowing while a visual event
# completes / commentary queues, fast-forwarding dead gaps -- with
# each commentary line released at its visual start and the next line
# waiting for visual completion + a readable dwell.  Speed labels are
# multipliers on that base (full game roughly
# 12 wall-min with dead time compressed; 2x/4x scale clock AND
# dwell together so sync holds at every speed).
# Beta13 lane A: base 4.0 -> 4.6 (footage eff. clock was 4.37 vs ~6
# old design; sweep in qa_beta13_laneA), highlights flush the stale
# routine queue so GOAL text/score/shots/banner land atomically, and
# the scorebug score/shots derive ONLY from released ledger events
# (_handle_event), never the physics snapshot -- beta12's snapshot
# score flipped ~2 wall-s before the GOAL line in footage.  The
# snapshot still supplies positions/period/clock (clock = present_t,
# dwell never lies to it).
try:
    from visualizer_engine import PresentationSync as _PresentationSync
except Exception:  # engine unavailable: uniform-clock fallback below
    _PresentationSync = None
try:
    from native_ui.widgets.visualizer_qt import (
        TrailBuffer as _TrailBuffer,
        authoritative_ring_pid as _authoritative_ring_pid,
        clamp_goalie_out_of_net as _clamp_goalie_out_of_net,
        derive_net_empty as _derive_net_empty,
        strength_pill_text as _strength_pill_text,
        separation_distance as _separation_distance,
        bob_amplitude as _bob_amplitude,
        token_radius as _token_radius,
        NET_BOXES as _NET_BOXES,
        STOPPAGE_TYPES as _STOPPAGE_TYPES)
except Exception:  # adapter unavailable: trail/ring degrade to off
    _TrailBuffer = None
    _authoritative_ring_pid = lambda snap: None
    _clamp_goalie_out_of_net = lambda x, y: (x, y)
    _derive_net_empty = lambda *a: (False, False)
    _strength_pill_text = lambda *a, **k: ""
    _separation_distance = lambda ri, rj, corner=False: 5.7 if corner \
        else ri + rj + 0.35
    _bob_amplitude = lambda goalie, spd: 0.0 if goalie else \
        min(0.55, max(0.0, spd or 0.0) * 0.02)
    _token_radius = lambda goalie: 3.1 if goalie else 2.45
    _NET_BOXES = ((8.6, 39.5, 11.0, 45.5), (189.0, 39.5, 191.4, 45.5))
    _STOPPAGE_TYPES = frozenset({"faceoff", "period_start"})
PRESENT_RATE = 5.0   # must match visualizer_engine.PRESENT_BASE_RATE
PRESENT_LOOKAHEAD = 15.0   # game-s fed ahead of the clock (peek window)
PRESENT_FEED_BUDGET = 240  # events fed per pump tick (bounds GUI block)

# In-game tactics whiteboard categories (mainline pbp_visual_sim parity:
# (team.tactics key, short label, tactics.py catalog attribute)).
_TAC_CATS = (
    ("forecheck", "Forechk", "FORECHECK_SYSTEMS"),
    ("neutral_zone", "NeutZne", "NEUTRAL_ZONE_SYSTEMS"),
    ("dzone", "D-Zone", "DZONE_SYSTEMS"),
    ("ozone", "O-Zone", "OZONE_SYSTEMS"),
    ("breakout", "Brkout", "BREAKOUT_SYSTEMS"),
    ("pp", "PowPly", "POWERPLAY_SYSTEMS"),
    ("pk", "PenKill", "PENALTY_KILL_SYSTEMS"),
)


class _ClickLabel(QLabel):
    """QLabel that fires a callback on mouse click (collapsible panels)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_click = None
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.LeftButton and callable(self.on_click):
                self.on_click()
        except Exception as e:
            print(f"[watch] strip click failed: {e}")
        super().mousePressEvent(event)


def _calc_winprob(home_score, away_score, period, clock,
                  home_shots, away_shots):
    """Home win probability: score lead + shot tilt, time-weighted.

    Faithful port of mainline pbp_visual_sim._calc_winprob.
    """
    lead = home_score - away_score
    try:
        t_rem = max(0.0, float(clock) + max(0, 3 - int(period)) * 1200)
    except Exception:
        t_rem = 3600.0
    x = lead * 1.7 / (1.0 + t_rem / 750.0)
    try:
        x += (int(home_shots) - int(away_shots)) * 0.015
    except Exception:
        pass
    p = 1.0 / (1.0 + math.exp(-x))
    return min(0.98, max(0.02, p))


def _momentum_reading(sim, mom, home_name, away_name):
    """Fused momentum (mainline pbp_visual_sim._momentum_reading parity).

    Prefers momentum.read_momentum(sim) when the sim carries a tracker;
    falls back to the local recent-events deques. Returns
    {"score": -100..100, "label", "drivers", "risk_home", "risk_away"}.
    """
    try:
        from momentum import read_momentum as _rm
        if sim is not None and \
                getattr(sim, "_momentum_events", None) is not None:
            return _rm(sim)
    except Exception:
        pass
    try:
        net = sum(mom.get("home", [])) - sum(mom.get("away", []))
    except Exception:
        net = 0.0
    s = max(-100.0, min(100.0, net / 24.0 * 100.0))
    side = "Even" if abs(s) < 15 else ("Home" if s > 0 else "Away")
    return {"score": s, "label": side, "drivers": [],
            "risk_home": 1.0, "risk_away": 1.0}


def _tension_color(v):
    if v >= 75:
        return TOKENS["danger_light"]
    if v >= 50:
        return TOKENS["orange"]
    if v >= 25:
        return TOKENS["gold"]
    return TOKENS["good_light"]


def _tension_mood(v):
    if v >= 75:
        return "BOILING"
    if v >= 50:
        return "CHIPPY"
    if v >= 25:
        return "HEATING"
    return "CALM"


def _tension_breakdown(home_team, away_team, gm, is_playoff=False,
                       series_game=0):
    """Pre-game tension drivers (mainline PBPVisualSim init parity).

    LATENT scaffolding: is_playoff/series_game are threaded from the
    entry's playoff state, but NEITHER codebase supports watching playoff
    games today -- mainline's open_pbp_window() accepts is_playoff/
    series_game, yet its only real callers (game_manager.py, main.py)
    never pass them, and its playoff path sims headless. Regular-season
    entries get (False, 0) and behave exactly as before. Enabling a
    watch-playoff-games feature would be NEW SCOPE in both codebases.
    """
    try:
        import reputation_system as _rs
        rivalries = getattr(getattr(gm, "league", None),
                            "rivalries", None) or []
        bd = _rs.game_tension_breakdown(
            home_team, away_team, rivalries,
            is_playoff=bool(is_playoff),
            series_game=int(series_game or 0))
        if isinstance(bd, dict):
            return bd
    except Exception:
        pass
    return {"tension": 0.0, "drivers": []}


def _playoff_context(entry):
    """(is_playoff, series_game) for a schedule entry.

    Playoff schedule entries carry playoff=True and series_game=N (the
    day sim routes them through the bracket). Regular-season entries get
    (False, 0) -- the tension baseline is byte-identical for them.
    """
    try:
        if isinstance(entry, dict) and entry.get("playoff"):
            try:
                sg = int(entry.get("series_game") or 1)
            except (TypeError, ValueError):
                sg = 1
            return True, max(1, sg)
    except Exception:
        pass
    return False, 0


def _side_of(name, home_name, away_name):
    """'home'/'away'/None for a team name (momentum attribution)."""
    try:
        n = str(name or "").strip().lower()
        if n and n == str(home_name or "").strip().lower():
            return "home"
        if n and n == str(away_name or "").strip().lower():
            return "away"
    except Exception:
        pass
    return None


def _resolve_gm(game):
    return getattr(game, "game_manager", None) or game


def _team_name(t):
    if isinstance(t, str):
        return t
    return safe_call(lambda: getattr(t, "team_name", str(t)), "?",
                      context="watch/team_name") or "?"


def _abbr(name):
    try:
        from native_ui.utils import TEAM_ABBR
        hit = TEAM_ABBR.get(name)
        if hit:
            return hit
    except Exception:
        pass
    try:
        return "".join(w[0] for w in str(name).split()[:2]).upper() or "?"
    except Exception:
        return "?"


def _date_key(value):
    try:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return datetime.strptime(value, "%Y-%m-%d").date()
    except (ValueError, AttributeError, TypeError):
        pass
    return None


def _fmt_clock(seconds):
    try:
        s = max(0, int(seconds))
        return f"{s // 60}:{s % 60:02d}"
    except Exception:
        return "0:00"


import re as _re
_CLOCK_PREFIX = _re.compile(r"^(?:P\d|OT|SO) \d+:\d{2} ")


def _readable_on(fill):
    """Black or white, whichever reads on `fill` (lane I tokens).

    Home numbers were always near-white: on a light team colour they
    washed out on white ice (tester defect 3).
    """
    try:
        lum = (0.299 * fill.red() + 0.587 * fill.green()
               + 0.114 * fill.blue()) / 255.0
    except Exception:
        lum = 0.0
    return QColor("#10131c") if lum > 0.55 else QColor("#ffffff")


def _strip_clock_prefix(text):
    """Drop a leading 'P1 18:52 ' from display text.

    Beta11 lane I single-clock rule: the scorebug is the only clock on
    the Visual tab. Ticker/PBP-strip entries are history; showing their
    own timestamps next to the scorebug read as three clocks lying
    (tester defect 2). The Text tab keeps full timestamps.
    """
    return _CLOCK_PREFIX.sub("", str(text or ""), count=1)


_TAG = _re.compile(r"<[^>]+>")


def _plain_no_clock(html):
    """Event HTML -> plain text with no clock prefix (ticker/strip)."""
    plain = _TAG.sub("", str(html or ""))
    for icon in ("🚨 ", "🥊 ", "⭐ "):
        plain = plain.replace(icon, "")
    return _strip_clock_prefix(plain.strip())


def _period_label(p):
    try:
        p = int(p)
    except (TypeError, ValueError):
        p = 1
    if p <= 3:
        return f"P{p}"
    if p == 4:
        return "OT"
    return "SO"


def _player_name(p):
    if p is None:
        return "Unknown"
    return (getattr(p, "full_name", None) or getattr(p, "name", None)
            or str(p))


def _pos_short(p):
    pos = safe_call(lambda: getattr(p, "primary_position", None),
                      context="watch/pos_short:position")
    val = safe_call(lambda: getattr(pos, "value", None),
                      context="watch/pos_short:value") or \
        safe_call(lambda: getattr(pos, "name", ""), "",
                  context="watch/pos_short:name") or ""
    return str(val)


def _is_goalie(p):
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(p)


# ----------------------------------------------------------------------
# Rink drawing (shared by the visualizer and the shot chart)
# ----------------------------------------------------------------------

_ICE = plain(TOKENS["text"])
_ICE_EDGE = plain(TOKENS["text_soft"])
_RED = plain(TOKENS["danger"])
_BLUE = plain(TOKENS["accent"])


def draw_rink(scene):
    """Draw an NHL rink (feet) into a QGraphicsScene. Never raises."""
    try:
        # Dark backdrop + ice surface
        bg = QGraphicsRectItem(-14, -14, RINK_L + 28, RINK_W + 28)
        bg.setBrush(QBrush(QColor(TOKENS["bg"])))
        bg.setPen(QPen(Qt.NoPen))
        bg.setZValue(-10)
        scene.addItem(bg)

        ice = QGraphicsRectItem(0, 0, RINK_L, RINK_W)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, RINK_L, RINK_W), 28, 28)
        ice_item = scene.addPath(path, QPen(_ICE_EDGE, 1.2), QBrush(_ICE))
        ice_item.setZValue(-9)

        # NHL geometry, corner-origin feet (200x85): goal lines 11 ft
        # from the end boards, blue lines 75/125 (25 ft either side of
        # centre -- the old 25/175 used centre-origin offsets as corner
        # coords, putting the blues through the faceoff circles and
        # making the neutral zone 150 ft wide; Caleb footage Dec 29).
        # Lines are clipped to the rounded ice so they never overshoot
        # the boards at the corners.
        # Clip parent: children are clipped to the rounded ice shape.
        from PySide6.QtWidgets import QGraphicsPathItem as _GPI
        from PySide6.QtWidgets import QGraphicsItem as _GI
        _clip = _GPI(path)
        _clip.setPen(QPen(Qt.NoPen))
        _clip.setBrush(QBrush(Qt.NoBrush))
        _clip.setFlag(_GI.ItemClipsChildrenToShape, True)
        _clip.setZValue(-8)
        scene.addItem(_clip)

        def _line(x, color, width=0.9):
            from PySide6.QtWidgets import QGraphicsLineItem as _GLI
            it = _GLI(x, 0, x, RINK_W, _clip)
            it.setPen(QPen(color, width))
            return it

        _line(100, _RED, 1.0)          # center red line
        _line(75, _BLUE, 1.0)          # blue lines
        _line(125, _BLUE, 1.0)
        _line(11, _RED, 0.25)          # goal lines (2 in)
        _line(189, _RED, 0.25)

        # Goalie trapezoids behind each net (NHL: 28 ft wide at the
        # goal line tapering to 22 ft at the end boards).
        for gx, flip in ((11, 1), (189, -1)):
            trap = QPainterPath()
            trap.moveTo(gx, RINK_W / 2 - 14)
            trap.lineTo(gx - flip * 11, RINK_W / 2 - 11)
            trap.lineTo(gx - flip * 11, RINK_W / 2 + 11)
            trap.lineTo(gx, RINK_W / 2 + 14)
            it = _GPI(trap, _clip)
            it.setPen(QPen(_RED, 0.4))
            it.setBrush(QBrush(Qt.NoBrush))

        # Center ice circle
        c = scene.addEllipse(100 - 15, RINK_W / 2 - 15, 30, 30,
                             QPen(_BLUE, 0.8), QBrush(Qt.NoBrush))
        c.setZValue(-8)
        dot = scene.addEllipse(100 - 1.2, RINK_W / 2 - 1.2, 2.4, 2.4,
                               QPen(Qt.NoPen), QBrush(_BLUE))
        dot.setZValue(-8)

        # Faceoff circles + dots: end dots 20 ft from the goal line,
        # 44 ft apart (y=20.5/64.5), 15 ft radius, with hash marks.
        # Neutral-zone dots 5 ft outside each blue line, same y.
        for fx, fy in ((31, 20.5), (31, 64.5), (169, 20.5), (169, 64.5)):
            ring = scene.addEllipse(fx - 15, fy - 15, 30, 30,
                                    QPen(_RED, 0.8), QBrush(Qt.NoBrush))
            ring.setZValue(-8)
            d = scene.addEllipse(fx - 1.2, fy - 1.2, 2.4, 2.4,
                                 QPen(Qt.NoPen), QBrush(_RED))
            d.setZValue(-8)
            for sgn in (-1, 1):
                for hy in (fy - 15, fy + 15):
                    h = scene.addLine(fx + sgn * 8.25, hy - 2,
                                      fx + sgn * 8.25, hy + 2,
                                      QPen(_RED, 0.5))
                    h.setZValue(-8)
        for fx, fy in ((70, 20.5), (70, 64.5), (130, 20.5), (130, 64.5)):
            d = scene.addEllipse(fx - 1.2, fy - 1.2, 2.4, 2.4,
                                 QPen(Qt.NoPen), QBrush(_RED))
            d.setZValue(-8)

        # Creases (light blue half-discs at each net, bulging toward
        # centre ice). Lane I: arcTo angles were wrong -- right crease
        # drew outside the boards, left was a sliver.
        for gx, flip in ((11, 1), (189, -1)):
            crease = QPainterPath()
            # Semicircle: diameter on the goal line, arc into the rink.
            # Qt arc angles: 0=east, counter-clockwise positive in
            # math coords but y is flipped, so sweep accordingly.
            if flip == 1:   # left net: arc toward +x
                crease.arcMoveTo(QRectF(gx - 6, RINK_W / 2 - 6, 12, 12), 90)
                crease.arcTo(QRectF(gx - 6, RINK_W / 2 - 6, 12, 12),
                             90, -180)
            else:           # right net: arc toward -x
                crease.arcMoveTo(QRectF(gx - 6, RINK_W / 2 - 6, 12, 12), 270)
                crease.arcTo(QRectF(gx - 6, RINK_W / 2 - 6, 12, 12),
                             270, -180)
            crease.closeSubpath()
            it = scene.addPath(crease, QPen(_BLUE, 0.6),
                               QBrush(QColor(173, 206, 250, 120)))
            it.setZValue(-7)

        # Nets: behind the goal line (shared NET_BOXES geometry --
        # straddling the line read as the goalie token half-clipped
        # by the net in beta21/22 footage). Frame + pale mesh so the
        # token (z=2, above) never looks cut by it.
        for x0, y0, x1, y1 in _NET_BOXES:
            net = scene.addRect(x0, y0, x1 - x0, y1 - y0,
                                QPen(_RED, 0.7),
                                QBrush(QColor(220, 60, 60, 70)))
            net.setZValue(-6)
    except Exception as e:
        print(f"[watch] draw_rink failed: {e}")


# ----------------------------------------------------------------------
# Live sim plumbing (module-level, like web_ui/screens/watch.py)
# ----------------------------------------------------------------------

_watch_lock = threading.Lock()
# PD-27: serializes _finish_sim so a double-fire (sim thread finally
# + any retry) cannot interleave two recordings of one watched game.
_finish_lock = threading.Lock()
_watch = {
    "thread": None, "queue": None, "sim": None,
    "events": [], "done": False, "error": None,
    "home": None, "away": None, "date": None,
    "home_name": "", "away_name": "",
    "home_abbr": "", "away_abbr": "",
    "id_meta": {}, "game": None,
    # OBS-3: set by _finish_sim when result processing failed and the
    # game was deliberately left UN-watched so the day sim re-processes
    # it. Surfaced loudly in the UI by WatchScreen._finish().
    "finish_alert": None,
    # Records the result; set by the sim thread, run by the GUI thread.
    "finish": None,
}

# When set (by schedule.py's Watch action), _next_game() returns this
# entry instead of auto-picking. Cleared after the sim starts.
_target_entry = None


def set_target_entry(entry):
    """Pin the next watch sim to a specific schedule entry (dict)."""
    global _target_entry
    _target_entry = entry


def _build_id_meta(home_team, away_team):
    meta = {}
    for idx, team in enumerate((home_team, away_team)):
        roster = safe_call(
            lambda: list(getattr(team, "roster", None) or []), [],
            context="watch/id_meta:roster") or []
        for p in roster:
            try:
                pid = getattr(p, "id", None)
                if pid is None:
                    continue
                meta[str(pid)] = {
                    "team": idx,
                    "name": _player_name(p),
                    "goalie": _is_goalie(p),
                    "jersey": str(safe_call(lambda: getattr(
                        p, "jersey_number", ""), "",
                        context="watch/id_meta:jersey") or ""),
                }
            except Exception:
                continue
    return meta


def _next_game(game):
    """Next unplayed game: user's team first, else any league game.

    If set_target_entry() pinned a specific schedule entry (e.g. from
    the schedule screen's Watch button), that entry wins.
    """
    global _target_entry
    if _target_entry is not None:
        entry = _target_entry
        _target_entry = None  # one-shot
        return entry
    try:
        from .schedule import (
            _schedule_entries, _game_played_state, _results_by_date)
    except Exception:
        return None
    try:
        gm = _resolve_gm(game)
        user_team = safe_call(lambda: getattr(gm, "user_team", None),
                                  context="watch/next_game:user_team")
        my_name = _team_name(user_team)
        today = safe_call(lambda: getattr(gm, "current_date", None),
                              context="watch/next_game:gm_date") or \
            safe_call(lambda: getattr(game, "current_date", None),
                      context="watch/next_game:game_date")
        today = _date_key(today)
        by_date = _results_by_date(game)
        mine, other = [], []
        for entry in _schedule_entries(game):
            try:
                played = _game_played_state(entry, game, by_date)[0]
                if played:
                    continue
                d = _date_key(entry.get("date"))
                if today is not None and d is not None and d < today:
                    continue
                hn, an = _team_name(entry.get("home_team")), \
                    _team_name(entry.get("away_team"))
                if not hn or not an or hn == "?" or an == "?":
                    continue
                (mine if (hn == my_name or an == my_name) else other)\
                    .append((d or date.max, entry))
            except Exception:
                continue
        mine.sort(key=lambda t: t[0])
        other.sort(key=lambda t: t[0])
        pool = mine or other
        return pool[0][1] if pool else None
    except Exception as e:
        print(f"[watch] _next_game failed: {e}")
        return None


def _team_obj(entry_team, gm):
    if not isinstance(entry_team, str):
        return entry_team
    want = entry_team.strip().lower()
    teams = safe_call(lambda: list(getattr(getattr(gm, "league", None),
                                      "teams", None) or []), [],
                      context="watch/team_obj:league_teams") or []
    for t in teams:
        if _team_name(t).strip().lower() == want:
            return t
    return None


class _FinishOnGuiThread(QObject):
    """Carries "the sim is over" from its thread to the GUI thread, which
    is the only one that may touch the league."""
    over = Signal()

    def __init__(self):
        super().__init__()
        self.over.connect(self._record, Qt.QueuedConnection)

    def _record(self):
        record_finished_game()


_finish_relay = None


def record_finished_game():
    """Record the watched game that has ended, once. GUI thread only."""
    with _watch_lock:
        finish, _watch["finish"] = _watch["finish"], None
        game = _watch["game"]
    if finish is None:
        return
    try:
        finish()
    finally:
        game.watched_game_live = False
        with _watch_lock:
            _watch["done"] = True
            # After Sim to End the next game ran off at once.
            _watch.update(pace_pause=False, pace_rate=PRESENT_RATE)


def _ensure_live_sim(game):
    """Start the authoritative SpatialHockeySim for the next game (background).

    Returns the _watch dict, or None when no game is available.
    """
    with _watch_lock:
        t = _watch["thread"]
        if t is not None and t.is_alive():
            return _watch
        _watch["error"] = None
        entry = _next_game(game)
        if entry is None:
            _watch["error"] = "No upcoming games on the schedule."
            return None
        gm = _resolve_gm(game)
        from mp_routes import is_mp_client
        if is_mp_client(gm):
            # The host plays this fixture; a second one here would put a
            # different result in front of this manager.
            _watch["error"] = ("The host plays the league's games, so this "
                               "one can't be watched from here.")
            return None
        # Watch must not bypass Continue: an illegal cap/roster (or
        # any blocker) stops the watched game exactly as it stops
        # the day, and a future fixture cannot be played early --
        # _next_game happily returned next week's game and the
        # result landed before its date.
        try:
            _label, _blockers = game.get_continue_state()
        except Exception as e:
            _watch["error"] = ("Could not verify Continue blockers "
                               f"({e}) \u2014 clear them on the hub first.")
            return None
        if _blockers:
            _first = str((_blockers[0] or {}).get("title")
                         or "action needed")
            _watch["error"] = (
                f"Can't watch yet \u2014 {len(_blockers)} Continue "
                f"blocker(s) first: {_first}. Clear them on the hub.")
            return None
        _today = _date_key(safe_call(
            lambda: getattr(gm, "current_date", None),
            context="watch/gate:date") or safe_call(
            lambda: getattr(game, "current_date", None),
            context="watch/gate:game_date"))
        _gdate = _date_key(entry.get("date"))
        if _today is not None and _gdate is not None and _gdate != _today:
            _watch["error"] = (
                f"That game is on {_gdate.isoformat()}, today is "
                f"{_today.isoformat()} \u2014 Continue to its game "
                "day, then Watch.")
            return None
        home = _team_obj(entry.get("home_team"), gm)
        away = _team_obj(entry.get("away_team"), gm)
        if home is None or away is None:
            _watch["error"] = "Could not resolve the next game's teams."
            return None
        try:
            # Beta16: spatial authoritative sim (EHM framework).
            # Watched result may differ from bulk sim (Caleb approved);
            # coach calls land live because sim paces with presentation.
            from spatial_hockey_engine import SpatialHockeySim
        except Exception as e:
            _watch["error"] = f"Sim engine unavailable: {e}"
            return None

        q = queue.Queue()
        # LATENT scaffolding: thread the entry's playoff context into the
        # sim. Mainline never passes its own is_playoff/series_game --
        # its playoff path sims headless, so this matches mainline parity
        # (neither codebase lets users watch playoff games today).
        # Regular-season entries get (False, 0) -- behavior unchanged.
        _po, _sg = _playoff_context(entry)
        from arena_atmosphere import mark_playoff_race
        safe_call(lambda: mark_playoff_race(gm.league),
                  context="watch/ensure_sim:race")
        # S1: actual preseason flag -- exhibitions must not flush
        # season stats (spatial sim snapshots/restores when preseason).
        from .schedule import _entry_preseason
        preseason = _entry_preseason(entry)
        # Per-event seed keyed by career seed + fixture identity:
        # reload+watch reproduces the game, and burning global-stream
        # draws on throwaway actions cannot reroll it. Changing lines
        # still changes the game (same seed, different inputs).
        try:
            from rng_state import event_seed as _event_seed
            _seed = _event_seed(
                getattr(gm, "rng_seed", None), "watched-game",
                str(_gdate), getattr(home, "team_name", ""),
                getattr(away, "team_name", ""), bool(preseason),
                bool(_po), int(_sg or 0))
        except Exception:
            _seed = None
        sim = SpatialHockeySim(home, away, seed=_seed, is_playoff=_po,
                      series_game=_sg, preseason=preseason,
                      rivalries=getattr(getattr(gm, "league", None),
                                        "rivalries", None))
        try:
            sim.league = safe_call(
                lambda: getattr(gm, "league", None),
                context="watch/ensure_sim:league")
        except Exception:
            pass
        sim.hold_stats = True
        game_date = _date_key(entry.get("date"))

        # Grudge-week presentation (canonical day-sim order: pre-game).
        # Never raises; no-ops when the matchup has no feud history.
        try:
            _gmkt = getattr(gm, "_grudge_week_market", None)
            if callable(_gmkt):
                _gmkt(game_date, home, away)
        except Exception:
            pass

        def _listener(ev):
            try:
                ev = dict(ev)
            except Exception:
                return
            try:
                q.put(ev)
            except Exception:
                pass
            try:
                with _watch_lock:
                    _watch["events"].append(ev)
                    if len(_watch["events"]) > _EVENTS_CAP:
                        del _watch["events"][:len(_watch["events"])
                                            - _EVENTS_CAP]
            except Exception:
                pass

        try:
            sim.pbp_listeners.append(_listener)
        except Exception:
            _watch["error"] = "Sim would not attach a PBP listener."
            return None

        def _run():
            # Capture run()'s own return (winner, loser, scores, game_log,
            # notable_events) -- the canonical inputs for result processing.
            run_result = None
            try:
                def _pace():
                    with _watch_lock:
                        if _watch.get("pace_pause"):
                            return 0.0
                        return float(_watch.get("pace_rate", 5.0))
                run_result = sim.run_paced(_pace)
            except Exception as e:
                try:
                    q.put({"type": "sim_error", "error": str(e)})
                except Exception:
                    pass
            finally:
                try:
                    hs = int(safe_call(
                        lambda: sim.home_score, 0,
                        context="watch/run:home_score") or 0)
                    aws = int(safe_call(
                        lambda: sim.away_score, 0,
                        context="watch/run:away_score") or 0)
                    per = int(safe_call(
                        lambda: sim.period, 3,
                        context="watch/run:period") or 3)
                    with _watch_lock:
                        _watch["finish"] = lambda: _finish_sim(
                            game, sim, home, away, hs, aws, per, game_date,
                            run_result, preseason=preseason)
                    q.put({"type": "game_end", "home_score": hs,
                           "away_score": aws, "period": per})
                    relay.over.emit()
                except Exception as e:
                    _set_finish_alert(f"The watched game broke off: {e}")
                    game.watched_game_live = False
                    with _watch_lock:
                        _watch["done"] = True

        _watch.update(
            thread=None, queue=q, sim=sim, events=[],
            done=False, error=None, game=game,
            home=home, away=away, date=game_date,
            preseason=preseason,
            home_name=_team_name(home), away_name=_team_name(away),
            home_abbr=_abbr(_team_name(home)),
            away_abbr=_abbr(_team_name(away)),
            id_meta=_build_id_meta(home, away),
            finish_alert=None,  # OBS-3: never leak a prior game's alert
        )
        global _finish_relay
        if _finish_relay is None:
            _finish_relay = _FinishOnGuiThread()
        relay = _finish_relay
        # Holds the calendar: the day would play this fixture again.
        game.watched_game_live = True
        thread = threading.Thread(target=_run, daemon=True,
                                  name="puck-watch-sim")
        _watch["thread"] = thread
        thread.start()
        return _watch


def _set_finish_alert(msg):
    """Record a loud, user-visible finish failure (OBS-3).

    Runs on the background sim thread; WatchScreen._finish() surfaces it
    on the GUI thread via the status line, the ticker, and a dialog.
    """
    with _watch_lock:
        _watch["finish_alert"] = msg
    print(f"[watch] FINISH ALERT: {msg}")


def _schedule_entry_watched(gm, today, hn, an):
    """Independent re-scan: is the schedule entry REALLY flagged watched?

    Fixback: the caller's ground truth, separate from whatever
    _mark_schedule_watched believes it did. Returns True only when a
    matching dict entry exists with watched=True. A still-tuple match
    (tuples cannot carry a flag) means the flag did NOT land.
    """
    try:
        league = safe_call(lambda: getattr(gm, "league", None), None,
                           context="watch/verify_watched:resolve_league")
        sched = safe_call(lambda: getattr(league, "schedule", None), None,
                          context="watch/verify_watched:resolve_schedule")
        if not sched:
            return False
        for g in sched:
            try:
                if isinstance(g, dict):
                    if _date_key(g.get("date")) != _date_key(today):
                        continue
                    if _team_name(g.get("home_team")) == hn and \
                            _team_name(g.get("away_team")) == an:
                        return bool(g.get("watched"))
            except Exception:
                continue
    except Exception:
        pass
    return False


def _mark_schedule_watched(gm, today, hn, an, hs, aws):
    """Flag the real schedule entry watched.

    Returns True iff an entry matched AND was flagged (matched-and-
    flagged); False on any silent non-match (date/team normalization
    drift -- e.g. a schedule date in a format _date_key does not parse)
    or on any exception mid-write. Callers must treat False as "the
    flag did NOT land" and verify independently.

    OBS-3: called ONLY after the result was confirmed recorded, so no
    exception path can leave a game marked-watched but unrecorded.
    Mirrors web_ui/screens/watch.py::_mark_game_watched for the watched
    flag. Dict entries get the flag in place. Tuple entries are
    immutable and -- worse -- simulate_day converts them to FRESH dicts
    (game_manager.py), which would drop any flag. So replace a matching
    tuple in-place with an equivalent dict carrying watched=True.
    simulate_day then takes the dict path (same object, flag preserved)
    and its `game.get('watched')` guard skips re-simming. This surpasses
    the web version, which skips tuples entirely.
    """
    try:
        league = safe_call(lambda: getattr(gm, "league", None), None,
                           context="watch/finish_sim:resolve_league")
        sched = safe_call(lambda: getattr(league, "schedule", None), None,
                          context="watch/finish_sim:resolve_schedule")
        if sched is None:
            return False
        for idx, g in enumerate(sched):
            try:
                if isinstance(g, dict):
                    if _date_key(g.get("date")) != _date_key(today):
                        continue
                    if _team_name(g.get("home_team")) == hn and \
                            _team_name(g.get("away_team")) == an:
                        g["watched"] = True
                        g["watched_home_score"] = hs
                        g["watched_away_score"] = aws
                        return True
                elif isinstance(g, tuple) and len(g) >= 3:
                    # (date, home_team, away_team[, ...]) -- match and
                    # promote to a watched dict in place.
                    if _date_key(g[0]) != _date_key(today):
                        continue
                    if _team_name(g[1]) == hn and \
                            _team_name(g[2]) == an:
                        promo = {
                            "date": g[0],
                            "home_team": g[1],
                            "away_team": g[2],
                            "event_type": "GAME",
                            "watched": True,
                            "watched_home_score": hs,
                            "watched_away_score": aws,
                        }
                        # Fixback: preserve trailing tuple elements and
                        # any preseason flag instead of dropping them.
                        for _x in g[3:]:
                            try:
                                if isinstance(_x, dict):
                                    if "preseason" in _x:
                                        promo["preseason"] = bool(
                                            _x["preseason"])
                                    for _k, _v in _x.items():
                                        promo.setdefault(_k, _v)
                                else:
                                    promo.setdefault("_tuple_extra",
                                                     []).append(_x)
                            except Exception:
                                continue
                        sched[idx] = promo
                        return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _finish_sim(game, sim, home_team, away_team, hs, aws, period,
                game_date, run_result=None, preseason=None):
    """Never raises: fail-closed finish (OBS-3).

    Any unexpected failure leaves the game UN-watched and records a loud
    alert, so the day sim still processes it normally -- a stranded game
    (marked-watched but never recorded) is impossible by construction.
    """
    try:
        with _finish_lock:
            _finish_sim_impl(game, sim, home_team, away_team, hs, aws,
                             period, game_date, run_result,
                             preseason=preseason)
    except Exception as e:
        _set_finish_alert(
            "⚠️ The watched game could not be recorded "
            f"({type(e).__name__}: {e}). It was left un-watched so the "
            "day sim will process it normally -- advance the day to "
            "re-sim it.")


def _finish_sim_impl(game, sim, home_team, away_team, hs, aws, period,
                     game_date, run_result=None, preseason=None):
    if preseason is None:
        # Fall back to the sim's own flag (set at construction).
        preseason = bool(getattr(sim, "preseason", False))
    """Record the watched result canonically, then flag the entry watched.

    OBS-3 atomicity (fail-closed): the result is processed FIRST, the
    schedule entry is marked watched ONLY after the record is confirmed,
    and the career GP credit + narrative post-game hook run ONLY after
    the confirmed record too. A processing failure therefore leaves the
    game exactly as if it had never been watched -- no GP credited, no
    narrative effects fired, no watched flag -- so the day sim's
    `game.get('watched')` guard does not fire and the game is
    re-processed normally instead of stranded (and nothing
    double-counts on the re-process: neither the GP credit nor the
    narrative hook is idempotent).

    Routes the result through GameManager._process_single_game_result --
    the same canonical post-game pipeline the day-sim uses for GameSim
    games. That builder supplies player ratings, lines, TOI/fatigue,
    three stars, the media engine, news log, and narrative hooks, and it
    internally performs the record + standings update -- so the direct
    _record_game_result and _update_standings_fast calls that used to
    live here are gone (calling both double-recorded).

    Exactly-once: the spatial watched sim already flushed player season
    stats live, so stats_from_events=False; it modeled fights/brawls live,
    so the narrative hook runs with roll_incidents=False (the day-sim
    GameSim branch does the same -- rolling again would double-record
    incidents in the rivalry store).
    """
    # Lane I: an incomplete watched game must never be recorded as
    # final. Raising here is caught by _finish_sim (fail-closed):
    # the entry stays un-watched and the day sim re-processes it.
    gm = _resolve_gm(game)
    played_in = getattr(sim, "league", None)
    if played_in is not None and played_in is not getattr(
            gm, "league", None):
        return      # another career was opened meanwhile
    today = game_date or safe_call(
        lambda: getattr(gm, "current_date", None),
        context="watch/finish_sim:resolve_date")
    hn, an = _team_name(home_team), _team_name(away_team)
    # PD-27 exactly-once: this watched result was already recorded
    # (in-process token, set the moment a record lands -- including
    # a partial fallback record) or the schedule entry is already
    # flagged watched (save/load or replay straddling the horn).
    # Either way a second finish is a no-op: no second record, GP
    # credit, narrative hook, or standings update. A FAILED record
    # sets neither, so the fail-closed re-sim path still works.
    if getattr(sim, "_watched_result_recorded", False):
        return
    if _date_key(today) is not None and \
            _schedule_entry_watched(gm, today, hn, an):
        try:
            sim._watched_result_recorded = True
        except Exception:
            pass
        return
    _is_complete = getattr(sim, "is_complete", None)
    if callable(_is_complete) and not _is_complete():
        raise RuntimeError(
            "watched game incomplete "
            f"(period {getattr(sim, 'period', '?')}, "
            f"{hs}-{aws}); not recording as final")
    if getattr(sim, "hold_stats", False):
        sim.hold_stats = False
        if sim.record_stats:
            sim._flush_season_stats()
    # NOTE (OBS-3): the schedule entry is NOT flagged here. It is marked
    # watched only at the very end, after the result is confirmed
    # recorded -- see _mark_schedule_watched below.
    # 1. Canonical inputs: unpack the sim's own run() return
    #    (winner, loser, scores, game_log, notable_events). If the sim
    #    raised mid-game, fall back to attribute reads / score-derived
    #    values so the game is still recorded.
    winner = loser = None
    events = notable = None
    try:
        if run_result is not None:
            winner, loser, _scores, events, notable = run_result
    except Exception:
        winner = loser = None
        events = notable = None
    if winner is None:
        # The canonical builder needs the winner as a team OBJECT (it
        # reads winner.team_name to label recent_results W/L/OTL); without
        # this both teams get labeled as losers in the feed.
        winner = home_team if hs > aws else away_team
    if loser is None:
        loser = away_team if winner is home_team else home_team
    if events is None:
        events = safe_call(
            lambda: list(getattr(sim, "game_log", None) or []), [],
            context="watch/finish_sim:game_log") or []
    if notable is None:
        notable = safe_call(
            lambda: list(getattr(sim, "notable_events", None) or []), [],
            context="watch/finish_sim:notable") or []
    # 2. Pre-compute OT/SO detection from the sim's notable events (used
    #    by the post-record pipeline and the fallback record below).
    went_ot = any(isinstance(e, dict) and e.get("period", 0) > 3
                  for e in notable)
    went_so = any(isinstance(e, dict) and
                  (e.get("period", 0) == 5
                   or e.get("event") == "Shootout Goal")
                  for e in notable)
    # 3. Record the result FIRST (OBS-3 atomicity). The schedule entry is
    #    only flagged watched afterwards, on a confirmed record -- so a
    #    failure here leaves the game un-watched and the day sim picks it
    #    up normally instead of stranding it.
    recorded = False
    _proc = getattr(gm, "_process_single_game_result", None)
    if callable(_proc):
        # Canonical: record + standings happen inside (exactly once). On
        # failure the fallback below is deliberately NOT run -- a partial
        # canonical write followed by a manual record would double-count.
        try:
            _proc(today, home_team, away_team, winner, loser,
                  (hs, aws), events, notable, sim,
                  stats_from_events=False, preseason=bool(preseason))
            recorded = True
        except Exception as e:
            _set_finish_alert(
                "⚠️ Result recording failed "
                f"({type(e).__name__}: {e}). The game was left un-watched "
                "so the day sim will re-process it -- advance the day to "
                "re-sim it. (It is NOT recorded yet.)")
    else:
        # Fallback: the game manager predates the canonical API. Record
        # the raw sim output the old way so the game is never dropped.
        # Exactly-once: this branch only runs when the canonical call
        # above did not, so record + standings still happen exactly once.
        # Fixback (REV-D1 blocker): "confirmed record" means the FULL
        # pipeline (record + standings). recorded is set True ONLY after
        # both succeed. If the standings update raises after a successful
        # record, recorded stays False and the game stays un-watched, and
        # the alert says exactly what happened -- never the false "(It is
        # NOT recorded yet.)", and never prescribing "advance the day to
        # re-sim it" (the watched flag would make re-processing
        # impossible, and the standings gap would never self-heal).
        _fallback_recorded = False
        try:
            rec = getattr(game, "_record_game_result", None)
            if callable(rec):
                rec({
                    "date": today,
                    "home_team": home_team,
                    "away_team": away_team,
                    "home_score": hs,
                    "away_score": aws,
                    "winner": winner,
                    "watched": True,
                    "overtime": went_ot,
                    "shootout": went_so,
                    "events": events,
                    "notable_events": notable,
                    "event_log": list(
                        getattr(sim, "event_log", None) or []),
                    "game_stats": dict(
                        getattr(sim, "game_stats", None) or {}),
                    "team_stats": dict(
                        getattr(sim, "team_stats", None) or {}),
                })
                _fallback_recorded = True
            else:
                gr = getattr(game, "game_results", None)
                if isinstance(gr, list):
                    gr.append({
                        "date": today,
                        "home_team": home_team,
                        "away_team": away_team,
                        "home_score": hs,
                        "away_score": aws,
                        "winner": winner,
                    })
                    _fallback_recorded = True
            if gm is not None and not isinstance(home_team, str) \
                    and not isinstance(away_team, str):
                upd = getattr(gm, "_update_standings_fast", None)
                if callable(upd):
                    upd(home_team, away_team, winner, (hs, aws),
                        went_to_ot=went_ot, shootout=went_so,
                        preseason=bool(preseason))
            recorded = _fallback_recorded
        except Exception as e:
            if _fallback_recorded:
                # PD-27: a record DID land; a retry must not add a
                # second one on top of the standings gap.
                try:
                    sim._watched_result_recorded = True
                except Exception:
                    pass
                # Partial record: the game IS in game_results but the
                # standings were never updated. Left un-watched on
                # purpose, but re-processing would double-count -- the
                # record and standings are out of sync and only a dev
                # can reconcile them.
                _set_finish_alert(
                    "⚠️ The game WAS recorded, but the standings update "
                    f"failed ({type(e).__name__}: {e}). The game was left "
                    "un-watched, but the record and standings are now "
                    "out of sync -- re-processing would double-count. Do "
                    "NOT advance the day until a dev repairs the "
                    f"standings for {hn} vs {an} on {_date_key(today)}.")
            else:
                _set_finish_alert(
                    "⚠️ Fallback result recording failed "
                    f"({type(e).__name__}: {e}). The game was left un-watched "
                    "so the day sim will re-process it -- advance the day to "
                    "re-sim it. (It is NOT recorded yet.)")
    # 4. Fixback: career GP credit + narrative post-game run ONLY on a
    #    confirmed record, AFTER it. The day-sim's `game.get('watched')`
    #    guard is the only anti-double-count: if the record above failed
    #    and the day sim re-processes the game, any GP credit or
    #    narrative effects already fired would double-count. Neither is
    #    idempotent (_credit_nhl_games_played increments blindly; the
    #    narrative hook logs stories/effects per call), so the only
    #    correct option is to hold them until the record is confirmed --
    #    the docstring's "result is processed FIRST" claim is now true.
    if recorded:
        # PD-27: claim exactly-once BEFORE the non-idempotent GP /
        # narrative hooks, so any re-entry from here is a no-op.
        try:
            sim._watched_result_recorded = True
        except Exception:
            pass
        if gm is not None and hasattr(sim, "_analytics_logs"):
            try:
                from shot_charts import ShotChartStore, chart_of
                chart = chart_of(sim, str(today)[:10])
                if chart:
                    if getattr(gm, "shot_chart_store", None) is None:
                        gm.shot_chart_store = ShotChartStore()
                    gm.shot_chart_store.add(chart)
            except Exception as e:
                print(f"[watch] shot chart not stored: {e!r}")
        try:
            _credit = getattr(gm, "_credit_nhl_games_played", None)
            if callable(_credit):
                _credit(home_team, away_team, preseason=bool(preseason))
        except Exception:
            pass
        try:
            _npg = getattr(gm, "_narrative_postgame", None)
            if callable(_npg):
                _user_team = safe_call(
                    lambda: getattr(gm, "user_team", None),
                    context="watch/finish_sim:user_team")
                _npg(sim, home_team, away_team, (hs, aws),
                     went_ot=went_ot, shootout=went_so,
                     roll_incidents=False,
                     deliver_headlines=bool(
                         _user_team is not None
                         and _user_team in (home_team, away_team)),
                     game_date=today)
        except Exception:
            pass
    # 5. Lore: deliver any headlines the sim collected -- the same call
    #    the day-sim makes right after result processing.
    try:
        import headlines as _hl_mod
        _drain = getattr(_hl_mod, "drain_sim_headlines", None)
        if callable(_drain):
            _drain(gm, sim)
    except Exception:
        pass
    # 6. OBS-3: flag the schedule entry watched ONLY on a confirmed
    #    record. Every failure path above leaves the game un-watched, so
    #    the day sim still processes it -- no stranded games, ever.
    #    Fixback: the flag write can silently non-match (date/team
    #    normalization drift) or throw mid-write. A recorded-but-UNWATCHED
    #    game is re-simmed by the day sim as a brand-new game (the
    #    `game.get('watched')` guard is the only anti-double-count),
    #    producing TWO divergent results. So the flag is re-scanned
    #    independently; if it did not land, the "success" path is blocked
    #    with a loud alert -- never a silent success.
    if recorded:
        flagged = _mark_schedule_watched(gm, today, hn, an, hs, aws)
        if not flagged or not _schedule_entry_watched(gm, today, hn, an):
            _set_finish_alert(
                "⚠️ The game WAS recorded, but the schedule entry could "
                f"NOT be flagged watched ({hn} vs {an} on "
                f"{_date_key(today)}). The watched-flag write silently "
                "non-matched (date/team format drift) or threw mid-write. "
                "If the day sim re-processes this game it will "
                "double-count it -- do NOT advance the day until a dev "
                "repairs the flag on the schedule entry.")


def _normalize_gs(game_stats):
    out = {}
    try:
        for pid, st in (game_stats or {}).items():
            if isinstance(st, dict):
                out[str(pid)] = st
    except Exception:
        pass
    return out


# ----------------------------------------------------------------------
# Natural-language event text (ported from watch_modes.js eventLine)
# ----------------------------------------------------------------------

def _shot_detail(ev):
    bits = []
    if ev.get("shot_type"):
        bits.append(str(ev["shot_type"]).replace("_", " "))
    if ev.get("location"):
        bits.append(str(ev["location"]).replace("_", " "))
    d = ev.get("distance")
    if d is not None:
        try:
            bits.append(f"{round(float(d))} ft")
        except Exception:
            pass
    return f" ({', '.join(bits)})" if bits else ""


def _is_highlight_ev(ev):
    """Item 8: commentary priority >= 85 presents as a highlight
    (fast-forward + big-moment beat); unenriched streams keep the
    legacy highlight type set."""
    prio = ev.get("commentary_priority")
    if isinstance(prio, (int, float)):
        return prio >= 85
    return str(ev.get("type", "")) in _HIGHLIGHT_TYPES


def _event_text(ev):
    """(html, big) for one pbp event."""
    t = str(ev.get("type", ""))
    clk = _fmt_clock(ev.get("clock", 0))
    pl = _period_label(ev.get("period", 1))
    pre = f'<span style="color:{TOKENS["muted2"]}">{pl} {clk}</span> '
    # Item 8: every enriched event carries its table-driven line;
    # render it for all types (goal keeps siren + score suffix).
    # Unenriched events fall through to the legacy branches below.
    comm = ev.get("commentary")
    if comm:
        big = bool(ev.get("commentary_big")) or _is_highlight_ev(ev)
        if t == "goal":
            score = (f" <b>{ev.get('away_score', 0)}–"
                     f"{ev.get('home_score', 0)}</b> (away–home)")
            return pre + f"🚨 <b>{comm}</b>{score}", True
        if big:
            return pre + f"<b>{comm}</b>", True
        return pre + str(comm), False
    if t == "game_start":
        return (pre + f"<b>Puck drop: {ev.get('away_team','')} at "
                f"{ev.get('home_team','')}</b>", True)
    if t == "period_start":
        return pre + f"Start of period {ev.get('period', 1)}.", False
    if t == "period_end":
        return pre + f"End of period {ev.get('period', 1)}.", False
    if t == "game_end":
        return pre + "<b>Final.</b>", True
    if t == "shot":
        return (pre + f"Shot — <b>{_player_name(ev.get('shooter'))}</b>"
                f"{_shot_detail(ev)}.", False)
    if t == "missed_shot":
        return (pre + f"Missed — <b>{_player_name(ev.get('shooter'))}</b>"
                f"{_shot_detail(ev)}.", False)
    if t == "blocked_shot":
        blk = ev.get("blocker")
        by = f" by <b>{_player_name(blk)}</b>" if blk else ""
        return (pre + f"Blocked — <b>{_player_name(ev.get('shooter'))}</b>"
                f"{_shot_detail(ev)}{by}.", False)
    if t == "goal":
        a = ev.get("assists") or []
        al = (f" <span style=\"color:{TOKENS['muted2']}\">(assists: "
              f"{', '.join(_player_name(x) for x in a)})</span>") if a else ""
        score = (f" <b>{ev.get('away_score', 0)}–"
                 f"{ev.get('home_score', 0)}</b> (away–home)")
        en = " <b>(empty net)</b>" if ev.get("empty_net") else ""
        return (pre + "🚨 <b>GOAL — "
                f"{_player_name(ev.get('shooter'))}</b>"
                f"{_shot_detail(ev)}{al}{en}{score}", True)
    if t == "penalty":
        inf = ev.get("infraction") or ev.get("reason") or "infraction"
        mins = ev.get("minutes")
        m = f" ({mins} min)" if mins else ""
        return (pre + f"<b>Penalty</b> — {_player_name(ev.get('player'))}"
                f" ({inf}){m}.", True)
    if t == "penalty_shot":
        return (pre + f"<b>Penalty shot</b> — "
                f"{_player_name(ev.get('player'))}.", True)
    if t == "hit":
        return (pre + f"Hit — <b>{_player_name(ev.get('hitting_player'))}</b>"
                f" on <b>{_player_name(ev.get('target_player'))}</b>.",
                False)
    if t == "fight":
        text = (f"🥊 <b>Fight!</b> {_player_name(ev.get('player'))} and "
                f"{_player_name(ev.get('opponent'))} drop the gloves")
        return (pre + text + (
            f", and <b>{_player_name(ev['winner'])}</b> takes it."
            if ev.get("winner") else ", and nobody wins it."), True)
    if t == "milestone":
        kind = str(ev.get("kind", "milestone")).replace("_", " ").title()
        pl_ = ev.get("player")
        who = f" — <b>{_player_name(pl_)}</b>" if pl_ else ""
        return pre + f"⭐ <b>{kind}</b>{who}", True
    if t == "icing":
        return pre + "Icing.", False
    if t == "offside":
        return pre + "Offside.", False
    if t == "goalie_pulled":
        return (pre + "<b>Empty net — goalie pulled.</b>", True)
    if t == "save":
        q = ev.get("shot_quality")
        qd = f" ({q} danger)" if q else ""
        # Beta13: sim emits goalie=, watch read goaltender= -- every
        # save read "Save — Unknown" (20/20 on seed-7 stream, and in
        # beta12 footage).  Accept both field names.
        goalie = ev.get("goalie") or ev.get("goaltender")
        return (pre + f"Save — <b>{_player_name(goalie)}</b>"
                f"{qd}.", False)
    if t == "pass":
        # Beta13: pass is 64% of commentary lines and every one read
        # "pass." (537/537 identical, seed-7) -- identical repeats
        # read as a ~10 wall-s centre hold in beta12 footage even
        # though lines were releasing.  The sim already enriches
        # pass events with named, subtype-varied commentary
        # (commentary_micro_events, deterministic); use it.  Pure
        # function of the event: same ev, same text, every renderer.
        comm = ev.get("commentary")
        if comm:
            return pre + str(comm), False
        passer = _player_name(ev.get("passer"))
        receiver = _player_name(ev.get("receiver"))
        if ev.get("completed") is False:
            inter = ev.get("interceptor")
            if inter:
                return (pre + f"Picked off — <b>{_player_name(inter)}</b>"
                        f" reads {passer}'s pass.", False)
            return pre + f"{passer}'s pass doesn't connect.", False
        return pre + f"{passer} to {receiver}.", False
    if t == "battle":
        winner = ev.get("winner")
        a = _player_name(ev.get("player_a"))
        b = _player_name(ev.get("player_b"))
        if winner:
            return (pre + f"Board battle — <b>{_player_name(winner)}</b>"
                    f" comes away with it.", False)
        return pre + f"Board battle: {a} vs {b}.", False
    if t == "goalie_freeze":
        goalie = ev.get("goalie") or ev.get("goaltender")
        return (pre + f"<b>{_player_name(goalie)}</b> freezes the puck.",
                False)
    if t == "line_change":
        return (pre + f'<span style="color:{TOKENS["muted2"]}">'
                f"Line change.</span>", False)
    if t == "faceoff":
        winner = ev.get("winner_player")
        if winner:
            return (pre + f'<span style="color:{TOKENS["muted2"]}">'
                    f"Faceoff — {_player_name(winner)} wins it.</span>",
                    False)
        return pre + f'<span style="color:{TOKENS["muted2"]}">Faceoff.</span>', False
    if t == "sim_error":
        return pre + f"<b>Sim error:</b> {ev.get('error', '')}", True
    return (pre + f'<span style="color:{TOKENS["muted2"]}">'
            f"{t.replace('_', ' ')}.</span>", False)


# ----------------------------------------------------------------------
# Screen
# ----------------------------------------------------------------------

class _RinkView(QGraphicsView):
    """The rink, which tells the screen where it was clicked."""

    clicked = Signal(object)

    def mousePressEvent(self, event):
        self.clicked.emit(event)


class _ClickScene(QGraphicsScene):
    """QGraphicsScene that forwards mouse presses to a callback.

    Assigning ``scene.mousePressEvent = fn`` on an instance does NOT work
    in real Qt (event dispatch calls the C++ virtual), so this subclass
    is required for the shot chart's click-to-inspect markers.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_click = None

    def mousePressEvent(self, event):
        try:
            if callable(self.on_click):
                self.on_click(event)
        except Exception as e:
            print(f"[watch] chart click failed: {e}")
        super().mousePressEvent(event)


class WatchScreen(BaseScreen):
    """Live game viewer: Qt rink visualizer + text / chart / box modes."""

    title = "Watch"

    def __init__(self, game, main_window, parent=None):
        self._watching = False
        self._shown_sim = None      # the game this page is set up for
        self._paused = False
        self._finished = False
        self._speed = 1.0  # Lane C clean default (was 2x)
        self._follow_puck = False
        self._follow_player_pid = None  # str(pid) the camera follows
        self._hold_until = 0.0
        self._skate = None          # latest skate snapshot
        self._score = {"home": 0, "away": 0}
        self._period = 1
        self._clock = 20 * 60
        self._dots = {}             # str(pid) -> QGraphicsEllipseItem
        self._puck_item = None
        self._text_count = 0
        self._last_box_refresh = 0.0
        self._box_head = None  # pass11: live box header label
        self._box_head_text = ""
        # D-11 (mainline pbp_visual_sim parity): live game-state meters.
        self._winprob = 0.5         # home win probability
        self._shots = {"home": 0, "away": 0}
        self._mom = {"home": deque(maxlen=10), "away": deque(maxlen=10)}
        self._tension_base = {"tension": 0.0, "drivers": []}
        self._tension_live = []     # in-game contributors: {label, points}
        self._momentum_open = False
        self._tension_open = False
        self._last_strip_refresh = 0.0
        self._matchup_tick = 0.0
        self._fast_forward = False  # sim-to-end: drain the queue instantly
        self._suppress_beats = False
        # Beta11 lane G presentation clock state.
        self._pending = []          # received events, release order
        self._feed_i = 0            # fed into physics engine up to here
        self._release_i = 0         # released to UI up to here
        self._present_t = 0.0       # presentation clock, game-seconds
        self._max_event_t = 0.0     # highest event t received
        self._present_last_wall = None
        self._slow_until = 0.0      # big-moment slow-mo (wall time)
        self._slow_factor = 1.0
        # Beta12 lane A event-driven sync state.
        self._sync = _PresentationSync() if _PresentationSync else None
        self._sync_fed_i = 0        # pending fed into sync up to here
        self._sync_ready = deque()  # sync-released, awaiting pump order
        self._bob_phase = {}        # pid -> stride phase (display bob)
        self._prev_disp = {}        # pid -> last displayed (x, y)
        self._released_texts = deque(maxlen=40)
        # Beta11 lane I: presented (released) non-skate events + counts.
        # Stats overlay / shot chart / box score read THESE, never
        # _watch["events"] or sim.game_stats -- the sim thread runs
        # ahead, so those showed the future (Final during P1).
        # Pass 3: one event ledger (native_ui.watch_ledger).  Header,
        # overlay, chart, live box and scoring summary are all
        # projections of it; _score/_shots/_released_events/
        # _presented_counts alias its dicts so existing readers see
        # ledger state, never a second counter.
        self._ledger = WatchLedger()
        self._released_events = self._ledger.events
        self._presented_counts = self._ledger.counts
        self._score = self._ledger.score
        self._shots = self._ledger.shots
        self._snap_members = None   # last rendered on-ice pid set
        self._home_name = ""
        self._away_name = ""
        # D-11: in-game tactics whiteboard state (mainline parity).
        self._tac_pending = {}      # cat -> system key (coach-control mode)
        self._tac_response_text = ""
        self._tac_built = False
        self._card_dialog = None    # player-card popup (InGamePopup port)
        self._three_stars_dialog = None  # closed on hideEvent
        # Beta closure: physics visualizer (rink_geometry +
        # visualizer_engine via PhysicsVisualizer), banner, labels, FX.
        self._physics = None
        self._label_mode = "numbers"
        self._fx_on = True  # beta14 puck trace default (EHM readability)
        self._trail_items = []
        # Beta15 lane B: capped/fading trail that clears on stoppage
        # resets (was 48 full-alpha segments joined across the rink
        # at a faceoff).  Burst rings expire (were permanent).
        self._trail = _TrailBuffer() if _TrailBuffer else None
        self._burst_items = []   # [(item, born_wall, x, y)]
        self._ring_pid = None    # single authoritative ring owner
        super().__init__(game, main_window, parent)

        self._pump_timer = QTimer(self)
        self._pump_timer.setInterval(50)
        self._pump_timer.timeout.connect(self._pump)
        # Lane C smoothness: snapshots arrive at 10Hz; tokens used to
        # teleport between them (choppiness = immersion killer). A 60fps
        # render timer eases tokens/puck toward the latest snapshot.
        self._targets = {}      # pid -> (x, y)
        self._puck_target = None
        self._carrier_pid = None
        self._carrier_ring = None
        self._strength = ""
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(16)
        self._render_timer.setTimerType(Qt.PreciseTimer)
        self._render_timer.timeout.connect(self._interp_tick)
        # NOT started here: 60fps forever (even hidden/finished) was
        # the audit's watch-timer leak. showEvent starts it,
        # hideEvent/_finish stop it.

        # Keyboard: Space = pause, C = camera (web parity).
        QShortcut(QKeySequence(Qt.Key_Space), self,
                  activated=self._toggle_pause,
                  context=Qt.WindowShortcut)
        QShortcut(QKeySequence("C"), self,
                  activated=self._toggle_camera,
                  context=Qt.WindowShortcut)

    # -- layout -------------------------------------------------------

    def _build_body(self):
        # Scorebug
        self._scorebug = QLabel("—")
        self._scorebug.setObjectName("dialog-title")
        self._scorebug.setAlignment(Qt.AlignCenter)
        # Pass11 defect 2: PP pill clipped at right edge ("[PP BUF 5")
        # when the one-line rich text exceeded the label width.
        # Word-wrap lets the pill drop to a second centred line
        # instead of clipping; minimum width 0 so layout can shrink.
        self._scorebug.setWordWrap(True)
        self._scorebug.setMinimumWidth(0)
        self._layout.addWidget(self._scorebug)

        # D-11 (mainline pbp_visual_sim parity): live game-state strips --
        # win-probability meter, momentum bar, tension meter, matchup
        # (shadowing) indicator.
        strip = QHBoxLayout()
        strip.setSpacing(12)
        self._winprob_bar = QProgressBar()
        self._winprob_bar.setRange(0, 100)
        self._winprob_bar.setValue(50)
        self._winprob_bar.setTextVisible(False)
        self._winprob_bar.setFixedWidth(110)
        self._winprob_bar.setFixedHeight(10)
        self._winprob_bar.setToolTip("Home win probability (score lead + "
                                     "shot tilt, time-weighted)")
        strip.addWidget(QLabel("Win prob:"))
        strip.addWidget(self._winprob_bar)
        self._winprob_label = QLabel("50%")
        style_text(self._winprob_label, None, None, "bold")
        strip.addWidget(self._winprob_label)
        strip.addSpacing(8)
        self._mom_bar = QProgressBar()
        self._mom_bar.setRange(0, 100)
        self._mom_bar.setValue(50)
        self._mom_bar.setTextVisible(False)
        self._mom_bar.setFixedWidth(110)
        self._mom_bar.setFixedHeight(10)
        self._mom_bar.setToolTip("Momentum: recent shots, goals, fights "
                                 "(click for drivers)")
        strip.addWidget(QLabel("Momentum:"))
        strip.addWidget(self._mom_bar)
        self._momentum_label = _ClickLabel("Even")
        self._momentum_label.setToolTip("Click for momentum drivers")
        self._momentum_label.on_click = self._toggle_momentum_panel
        strip.addWidget(self._momentum_label)
        strip.addSpacing(8)
        self._tension_label = _ClickLabel("🟢 CALM 0.0")
        self._tension_label.setToolTip("Game intensity (click for drivers)")
        self._tension_label.on_click = self._toggle_tension_panel
        strip.addWidget(QLabel("Tension:"))
        strip.addWidget(self._tension_label)
        strip.addSpacing(8)
        self._matchup_label = QLabel("Matchup: –")
        self._matchup_label.setToolTip("Live line matchup / shadowing")
        strip.addWidget(self._matchup_label)
        strip.addStretch()
        # Lane C EHM-clean default (Dec23 visual): winprob/momentum/
        # tension/matchup strip is opt-in, not default clutter.
        self._strip_widget = QWidget()
        self._strip_widget.setLayout(strip)
        self._strip_widget.hide()
        self._layout.addWidget(self._strip_widget)
        # Collapsible driver panels (mainline momentum/tension panels).
        self._momentum_panel = QLabel("")
        self._momentum_panel.setWordWrap(True)
        style_text(self._momentum_panel, "muted", 12, None, extra="padding: 2px 4px;")
        self._momentum_panel.hide()
        self._layout.addWidget(self._momentum_panel)
        self._tension_panel = QLabel("")
        self._tension_panel.setWordWrap(True)
        style_text(self._tension_panel, "muted", 12, None, extra="padding: 2px 4px;")
        self._tension_panel.hide()
        self._layout.addWidget(self._tension_panel)

        # Controls: ONE row (lane I, defect 14). Was two rows + a
        # status line + tabs before the rink; rink was ~55% width.
        ctrl = QHBoxLayout()
        ctrl.setSpacing(5)
        ctrl.setContentsMargins(0, 2, 0, 2)
        self._btn_start = QPushButton("▶ Watch Next")
        self._btn_start.setObjectName("primary-btn")
        self._btn_start.setCursor(Qt.PointingHandCursor)
        self._btn_start.clicked.connect(self._start)
        ctrl.addWidget(self._btn_start)

        self._btn_pause = QPushButton("Pause")
        self._btn_pause.setCursor(Qt.PointingHandCursor)
        self._btn_pause.setEnabled(False)
        self._btn_pause.setToolTip("Start the game first, then pause")
        self._btn_pause.clicked.connect(self._toggle_pause)
        ctrl.addWidget(self._btn_pause)

        # D-11: sim-to-end (mainline PBPVisualSim._sim_to_end parity).
        self._btn_simend = QPushButton("Sim End")
        self._btn_simend.setCursor(Qt.PointingHandCursor)
        self._btn_simend.setEnabled(False)
        self._btn_simend.setToolTip("Skip ahead: consume the rest of the "
                                    "game instantly")
        self._btn_simend.clicked.connect(self._sim_to_end)
        ctrl.addWidget(self._btn_simend)

        ctrl.addWidget(QLabel("Speed:"))
        self._speed_box = QComboBox()
        for label, val in (("Auto", 0.0), ("0.5×", 0.5), ("1×", 1.0),
                           ("2×", 2.0), ("4×", 4.0)):
            self._speed_box.addItem(label, val)
        self._speed_box.setCurrentIndex(2)  # 1x clean default
        # Tooltip generated from PRESENT_RATE: beta22 label claimed
        # 6.0 while the clock ran the 5.0 base (~4.3-4.4 effective
        # under dense-action warp) -- a lying label, not a fast clock.
        self._speed_box.setToolTip(
            f"Presentation speed. 1x = {PRESENT_RATE:.1f} game-seconds "
            "per wall-second base (full game ~12 min, dead time "
            "fast-forwarded, dense action slowed so commentary "
            "matches the visuals, so the effective rate runs below "
            "base in busy stretches). "
            "0.5x/2x/4x scale clock and commentary dwell together. "
            "Auto hurries quiet stretches.")
        self._speed_box.currentIndexChanged.connect(
            lambda i: setattr(self, "_speed",
                              float(self._speed_box.itemData(i))))
        ctrl.addWidget(self._speed_box)
        self._btn_camera = QPushButton("Full Rink")
        self._btn_camera.setCursor(Qt.PointingHandCursor)
        self._btn_camera.clicked.connect(self._toggle_camera)
        ctrl.addWidget(self._btn_camera)

        self._btn_stats = QPushButton("Stats")
        self._btn_stats.setCheckable(True)
        self._btn_stats.setCursor(Qt.PointingHandCursor)
        self._btn_stats.setToolTip(
            "Toggle the live stats overlay (goals, shots, hits, penalties)")
        self._btn_stats.toggled.connect(self._toggle_stats_overlay)
        ctrl.addWidget(self._btn_stats)
        self._btn_strip = QPushButton("Meters")
        self._btn_strip.setCheckable(True)
        self._btn_strip.setCursor(Qt.PointingHandCursor)
        self._btn_strip.setToolTip(
            "Win probability / momentum / tension / matchup (opt-in)")
        self._btn_strip.toggled.connect(self._strip_widget.setVisible)
        ctrl.addWidget(self._btn_strip)
        self._btn_labels = QPushButton("Numbers")
        self._btn_labels.setCursor(Qt.PointingHandCursor)
        self._btn_labels.setToolTip("Cycle token labels: numbers / names / off")
        self._btn_labels.clicked.connect(self._cycle_labels)
        ctrl.addWidget(self._btn_labels)
        self._btn_fx = QPushButton("FX")
        self._btn_fx.setCheckable(True)
        self._btn_fx.setCursor(Qt.PointingHandCursor)
        self._btn_fx.setToolTip("Shot/puck trails + hit/goal bursts (opt-in)")
        self._btn_fx.toggled.connect(self._toggle_fx)
        ctrl.addWidget(self._btn_fx)
        self._btn_shot = QPushButton("Photo")
        self._btn_shot.setCursor(Qt.PointingHandCursor)
        self._btn_shot.setToolTip("Save rink screenshot (PNG)")
        self._btn_shot.clicked.connect(self._save_screenshot)
        ctrl.addWidget(self._btn_shot)

        self._btn_replay = QPushButton("Past")
        self._btn_replay.setToolTip("Past games / replays")
        self._btn_replay.setCursor(Qt.PointingHandCursor)
        self._btn_replay.clicked.connect(self._go_replay)
        ctrl.addWidget(self._btn_replay)
        for _b in (self._btn_start, self._btn_pause, self._btn_simend,
                   self._btn_camera, self._btn_stats, self._btn_strip,
                   self._btn_labels, self._btn_fx, self._btn_shot,
                   self._btn_replay):
            _b.setStyleSheet(
                "QPushButton { padding: 3px 7px; font-size: 12px; }")
        # Status rides the controls row (no dedicated line eating rink
        # height); long alerts still wrap via tooltip-sized text.
        self._status = QLabel("")
        style_text(self._status, "muted2", 12)
        self._status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ctrl.addWidget(self._status, 1)
        self._layout.addLayout(ctrl)
        # Beta16 live coaching row: line changes / timeout / goalie pull
        # act on the spatial sim while it plays (EHM framework).
        coach = QHBoxLayout(); coach.setSpacing(5)
        coach.setContentsMargins(0, 0, 0, 2)
        coach.addWidget(QLabel("Coach:"))
        self._coach_btns = []
        for ln in (1, 2, 3, 4):
            b = QPushButton(f"Line {ln}")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, n=ln: self._coach_line(n))
            coach.addWidget(b); self._coach_btns.append(b)
        for label, fn in (("Forecheck+", lambda: self._coach_forecheck(0.15)),
                          ("Forecheck-", lambda: self._coach_forecheck(-0.15)),
                          ("Timeout", self._coach_timeout),
                          ("Pull Goalie", self._coach_pull)):
            b = QPushButton(label); b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=fn: f())
            coach.addWidget(b); self._coach_btns.append(b)
        for b in self._coach_btns:
            b.setStyleSheet("QPushButton { padding: 3px 7px; font-size: 12px; }")
            b.setEnabled(False)  # live only once watching
        coach.addStretch(1)
        self._layout.addLayout(coach)

        # Modes
        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)

        # Visual -- letterbox side panels (density pass): the rink is
        # 200x85, so a wide window left huge black sides. Fill them
        # with lineups / live stats; centre keeps rink + ticker + PBP.
        visual = QWidget()
        vh = QHBoxLayout(visual)
        vh.setContentsMargins(0, 4, 0, 0)
        vh.setSpacing(6)
        self._side_away = self._make_side_panel("AWAY")
        vh.addWidget(self._side_away)
        centre = QWidget()
        vl = QVBoxLayout(centre)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(4)
        vh.addWidget(centre, 1)
        self._side_home = self._make_side_panel("HOME")
        vh.addWidget(self._side_home)
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(-5, -5, RINK_L + 10, RINK_W + 10)
        draw_rink(self._scene)
        self._view = _RinkView(self._scene)
        self._view.setRenderHint(QPainter.Antialiasing)
        # Beta9 perf: only repaint changed regions (tokens/puck),
        # not the whole rink viewport on every 16ms interp tick.
        self._view.setViewportUpdateMode(
            QGraphicsView.SmartViewportUpdate)
        self._view.setOptimizationFlag(
            QGraphicsView.DontSavePainterState, True)
        self._view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._view.setMinimumHeight(360)
        vl.addWidget(self._view, 1)
        # Click-to-follow: clicking a player dot makes the camera follow
        # that skater (web parity). Click empty ice to release.
        self._view.clicked.connect(self._rink_click)
        # Stats overlay: floating panel over the rink (web parity).
        self._stats_overlay = QLabel("", self._view)
        style_text(self._stats_overlay, "text", 13, None, extra=f"background: rgba(11, 15, 26, 0.88); padding: 10px 14px; border-radius: 8px; border: 1px solid {TOKENS['border_strong']};")
        self._stats_overlay.setWordWrap(True)
        self._stats_overlay.move(12, 12)
        self._stats_overlay.setMinimumWidth(220)
        self._stats_overlay.hide()
        self._banner = QLabel("", self._view)
        self._banner.setAlignment(Qt.AlignCenter)
        style_text(self._banner, "gold", 22, 900, extra=f"background: rgba(11,15,26,0.92); padding: 10px 22px; border-radius: 10px; border: 2px solid {TOKENS['gold']};")
        self._banner.hide()
        self._ticker = QLabel("Press “Watch Next Game” to start a live sim.")
        self._ticker.setObjectName("ticker")
        self._ticker.setAlignment(Qt.AlignCenter)
        self._ticker.setWordWrap(True)
        vl.addWidget(self._ticker)
        self._pbp_strip = QLabel("")
        self._pbp_strip.setWordWrap(True)
        style_text(self._pbp_strip, "muted", 12, None, extra=f"background:{TOKENS['panel']}; border:1px solid {TOKENS['border']}; border-radius:6px; padding:5px 9px;")
        vl.addWidget(self._pbp_strip)
        self._tabs.addTab(visual, "Visual")

        # Text
        self._text_feed = QTextBrowser()
        self._text_feed.setOpenExternalLinks(False)
        self._tabs.addTab(self._text_feed, "Text")

        # Chart
        chart = QWidget()
        cl = QHBoxLayout(chart)
        cl.setContentsMargins(0, 4, 0, 0)
        self._chart_scene = _ClickScene(self)
        self._chart_scene.setSceneRect(-5, -5, RINK_L + 10, RINK_W + 10)
        self._chart_scene.on_click = self._chart_click
        draw_rink(self._chart_scene)
        self._chart_view = QGraphicsView(self._chart_scene)
        self._chart_view.setRenderHint(QPainter.Antialiasing)
        self._chart_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._chart_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._chart_view.setMinimumHeight(300)
        cl.addWidget(self._chart_view, 3)
        side = QVBoxLayout()
        side.setSpacing(8)
        self._chart_legend = QLabel("")
        self._chart_legend.setWordWrap(True)
        style_text(self._chart_legend, None, 13)
        side.addWidget(self._chart_legend)
        self._chart_detail = QLabel(
            "Click any shot marker for the play details.")
        self._chart_detail.setWordWrap(True)
        style_text(self._chart_detail, "muted2", 13)
        side.addWidget(self._chart_detail)
        side.addStretch()
        cl.addLayout(side, 1)
        self._tabs.addTab(chart, "Shot Chart")
        self._chart_markers = []  # [(item, ev_dict)]

        # Box
        box_scroll = QScrollArea()
        box_scroll.setWidgetResizable(True)
        box_scroll.setFrameShape(QFrame.NoFrame)
        box_inner = QWidget()
        self._box_layout = QVBoxLayout(box_inner)
        self._box_layout.setAlignment(Qt.AlignTop)
        self._box_layout.setSpacing(8)
        box_scroll.setWidget(box_inner)
        self._tabs.addTab(box_scroll, "Box Score")
        self._box_tab_index = self._tabs.count() - 1

        # D-11: in-game tactics whiteboard (mainline PBPVisualSim parity).
        tac_scroll = QScrollArea()
        tac_scroll.setWidgetResizable(True)
        tac_scroll.setFrameShape(QFrame.NoFrame)
        tac_inner = QWidget()
        self._tac_layout = QVBoxLayout(tac_inner)
        self._tac_layout.setAlignment(Qt.AlignTop)
        self._tac_layout.setSpacing(4)
        tac_scroll.setWidget(tac_inner)
        self._tabs.addTab(tac_scroll, "Tactics")
        self._tac_tab_index = self._tabs.count() - 1

        self._tabs.currentChanged.connect(self._on_tab_changed)

    # -- lifecycle ----------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        try:
            if not self._render_timer.isActive():
                self._render_timer.start()
            # Fit after layout settles (viewport final size).
            self._cam_sig = None
            QTimer.singleShot(0, self._apply_camera)
        except Exception:
            pass

    def hideEvent(self, event):
        super().hideEvent(event)
        try:
            self._render_timer.stop()
        except Exception:
            pass
        # Non-modal popups belong to this screen: beta22's Three Stars
        # dialog floated over the setup screen after navigation.
        for attr in ("_three_stars_dialog", "_card_dialog"):
            dlg = getattr(self, attr, None)
            if dlg is not None:
                try:
                    dlg.close()
                except Exception as e:
                    print(f"[watch] popup close failed: {e}")
                setattr(self, attr, None)

    def refresh(self):
        """Re-attach to a running sim (or show the idle state)."""
        try:
            with _watch_lock:
                running = (_watch["thread"] is not None
                           and _watch["thread"].is_alive())
                done = _watch["done"]
                err = _watch["error"]
            if running or (done and self._watching):
                self._attach()
            elif err and not self._watching:
                self._status.setText(err)
            if not self._watching:
                self._refresh_matchup_panels(live=False)
            self._render_chart()
        except Exception as e:
            print(f"[watch] refresh failed: {e}")

    def _attach(self):
        with _watch_lock:
            sim = _watch["sim"]
        # Per game, not per visit: the second game watched in a session
        # used to open on the first one's score, feed and dead buttons.
        if not self._watching or sim is not self._shown_sim:
            self._watching = True
            self._shown_sim = sim
            self._finished = False
            self._paused = False
            self._fast_forward = False
            self._suppress_beats = False
            self._pending = []
            self._feed_i = 0
            self._release_i = 0
            self._present_t = 0.0
            self._max_event_t = 0.0
            self._present_last_wall = None
            self._slow_until = 0.0
            self._slow_factor = 1.0
            if self._sync is not None:
                self._sync.reset()
            self._sync_fed_i = 0
            self._sync_ready.clear()
            self._bob_phase.clear()
            self._prev_disp.clear()
            self._released_texts.clear()
            self._ledger = WatchLedger(self._home_name,
                                       self._away_name)
            self._released_events = self._ledger.events
            self._presented_counts = self._ledger.counts
            self._score = self._ledger.score
            self._shots = self._ledger.shots
            self._snap_members = None
            self._targets.clear()
            self._skate = None
            self._text_count = 0
            self._text_feed.clear()
            # D-11: reset live meters for the new game.
            self._winprob = 0.5
            # Beta13: score is ledger state now; reset it explicitly
            # (the snapshot no longer overwrites it each tick).
            self._period = 1
            self._clock = 20 * 60
            self._mom = {"home": deque(maxlen=10), "away": deque(maxlen=10)}
            self._tension_live = []
            self._tac_pending = {}
            self._tac_response_text = ""
            self._momentum_open = False
            self._tension_open = False
            self._momentum_panel.hide()
            self._tension_panel.hide()
            self._btn_start.setEnabled(False)
            self._set_coach_enabled(True)
            self._btn_pause.setEnabled(True)
            self._btn_simend.setEnabled(True)
            self._btn_pause.setText("Pause")
            self._btn_simend.setText("Sim to End")
            self._status.setText("Live sim running in the background — "
                                 "Space pauses, C toggles the camera.")
            # D-11: pre-game tension drivers (mainline parity).
            try:
                with _watch_lock:
                    home, away = _watch["home"], _watch["away"]
                    self._home_name = _watch["home_name"]
                    self._away_name = _watch["away_name"]
                    self._ledger.home_name = self._home_name
                    self._ledger.away_name = self._away_name
                    _sim = _watch["sim"]
                gm = _resolve_gm(self.game)
                # Fixback: the live sim carries the real playoff context
                # (_ensure_live_sim threads it from the schedule entry).
                # Regular-season sims report (False, 0/1) -- baseline
                # identical to before.
                self._tension_base = _tension_breakdown(
                    home, away, gm,
                    is_playoff=bool(getattr(_sim, "is_playoff", False)),
                    series_game=int(getattr(_sim, "series_game", 0) or 0))
            except Exception:
                self._tension_base = {"tension": 0.0, "drivers": []}
            try:
                from ..widgets.visualizer_qt import PhysicsVisualizer
                with _watch_lock:
                    _h, _a = _watch["home"], _watch["away"]
                self._physics = PhysicsVisualizer(_h, _a)
                if not self._physics.available:
                    self._status.setText(
                        "Physics visualizer unavailable ("
                        + str(self._physics.error) + ") — raw skate view.")
            except Exception as e:
                self._physics = None
                print(f"[watch] physics visualizer init failed: {e}")
            self._refresh_strips(force=True)
        if not self._pump_timer.isActive():
            self._pump_timer.start()

    def _start(self):
        st = _ensure_live_sim(self.game)
        if st is None:
            with _watch_lock:
                err = _watch["error"] or "Could not start a live sim."
            self._status.setText(err)
            return
        self._attach()
        with _watch_lock:
            self._status.setText(
                f"Watching {_watch['away_name']} @ {_watch['home_name']} — "
                "live.")

    def _go_replay(self):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            fn("replay")

    # -- controls -----------------------------------------------------


    # -- beta16 live coaching on spatial sim --
    def _coach_side(self):
        """Only asked once _coach_ready has found the user's own club."""
        with _watch_lock:
            return "home" if self._my_tac_team() is _watch["home"] \
                else "away"

    def _coach_sim(self):
        with _watch_lock:
            return _watch.get("sim")
    def _coach_ready(self):
        """Live sim only: buttons used to act on a stale/finished
        sim (or none) and report success anyway."""
        sim = self._coach_sim()
        if sim is None or not self._watching or self._finished \
                or getattr(sim, "done", False):
            self._status.setText(
                "Coach controls are live once the game is running.")
            return None
        if self._my_tac_team() is None:
            self._status.setText("Your club isn't playing in this game.")
            return None
        return sim

    def _set_coach_enabled(self, on):
        on = on and self._my_tac_team() is not None
        for b in getattr(self, "_coach_btns", []):
            b.setEnabled(bool(on))

    def _coach_line(self, n):
        sim = self._coach_ready()
        if sim is None or not hasattr(sim, "set_line"):
            return
        # set_line returns False on a no-change (icing) stoppage;
        # the old code pre-set coach["line"] and claimed success.
        ok = sim.set_line(self._coach_side(), f_line=n)
        self._status.setText(
            f"Line {n} over the boards" if ok else
            "No line change allowed \u2014 icing stoppage.")
        if ok:
            self._refresh_matchup_panels(live=True)

    def _coach_forecheck(self, delta):
        sim = self._coach_ready()
        if sim is None or not hasattr(sim, "set_forecheck"):
            return
        side = self._coach_side()
        # Relative: +/- used to set absolute 1.35/0.70, so a second
        # press changed nothing while claiming an adjustment.
        cur = float(sim.coach[side].get("forecheck", 1.0))
        sim.set_forecheck(side, cur + delta)
        new = float(sim.coach[side]["forecheck"])
        self._status.setText(
            "Forecheck %.2f%s" % (new, " (max)" if new >= 1.6 else
                                   " (min)" if new <= 0.5 else ""))

    def _coach_timeout(self):
        sim = self._coach_ready()
        if sim is None or not hasattr(sim, "call_timeout"):
            return
        side = self._coach_side()
        if not sim.coach[side].get("timeout", True):
            self._status.setText("Timeout already used")
            return
        ok = sim.call_timeout(side)
        self._status.setText(
            "Timeout called" if ok else
            "No timeout allowed \u2014 icing stoppage.")

    def _coach_pull(self):
        sim = self._coach_ready()
        if sim is None or not hasattr(sim, "pull_goalie"):
            return
        side = self._coach_side()
        cur = sim.coach[side]["goalie_pull"]
        sim.pull_goalie(side, not cur)
        self._status.setText(
            "Goalie pulled \u2014 extra attacker on" if not cur
            else "Goalie back in")
        for b in getattr(self, "_coach_btns", []):
            if b.text() in ("Pull Goalie", "Goalie Back In"):
                b.setText("Goalie Back In" if not cur
                          else "Pull Goalie")
        self._refresh_matchup_panels(live=True)
    def _sync_pace(self):
        with _watch_lock:
            _watch["pace_pause"] = bool(self._paused)
            _watch["pace_rate"] = 100000.0 if self._fast_forward else \
                PRESENT_RATE * max(0.1, self._effective_speed())

    def _toggle_pause(self):
        if not self._watching or self._finished:
            return
        self._paused = not self._paused
        self._btn_pause.setText("▶ Resume" if self._paused else "Pause")
        self._ticker.setText("Paused — press Space to resume."
                             if self._paused else "")

    def _toggle_camera(self):
        self._follow_puck = not self._follow_puck
        # Clear player-follow when switching to puck/full-rink modes.
        self._follow_player_pid = None
        self._btn_camera.setText("Follow Puck"
                                 if self._follow_puck
                                 else "Full Rink")
        self._apply_camera()

    def _toggle_stats_overlay(self, checked):
        """Show/hide the live stats overlay (web's 📊 toggle parity)."""
        if checked:
            self._update_stats_overlay()
            self._stats_overlay.show()
            self._stats_overlay.raise_()
        else:
            self._stats_overlay.hide()

    def _rink_click(self, event):
        """Click a player dot to follow them; click empty ice to release."""
        try:
            pos = self._view.mapToScene(event.pos())
            best_pid, best_d = None, 6.0  # feet
            for pid, item in self._dots.items():
                d = ((item.pos().x() - pos.x()) ** 2 +
                     (item.pos().y() - pos.y()) ** 2) ** 0.5
                if d < best_d:
                    best_d, best_pid = d, pid
            if best_pid:
                self._follow_player_pid = best_pid
                self._follow_puck = False
                with _watch_lock:
                    meta = _watch["id_meta"]
                name = meta.get(best_pid, {}).get("name", "Player")
                self._btn_camera.setText(f"{name}")
                self._apply_camera()
                # D-11: player card popup (mainline InGamePopup port).
                self._show_player_card(best_pid)
            else:
                # Empty ice: release follow, back to full rink.
                if self._follow_player_pid:
                    self._follow_player_pid = None
                    self._btn_camera.setText("Full Rink")
                    self._apply_camera()
        except Exception as e:
            print(f"[watch] rink click failed: {e}")

    def _update_stats_overlay(self):
        """Refresh the overlay from PRESENTED state only (lane I).

        Was: counted _watch["events"] -- everything the sim thread had
        produced, i.e. final totals during P1.
        """
        try:
            with _watch_lock:
                a = _watch["away_abbr"] or "AWY"
                h = _watch["home_abbr"] or "HOM"
            c = getattr(self, "_presented_counts", {}) or {}
            s = self._score
            self._stats_overlay.setText(
                f"<b>{a} {s['away']} — {s['home']} {h}</b><br>"
                f"{_period_label(self._period)} {_fmt_clock(self._clock)}<br>"
                f"Shots: {self._shots['away']}-"
                f"{self._shots['home']}<br>"
                f"Hits: {c.get('hit', 0)}<br>"
                f"Penalties: {c.get('penalty', 0)}<br>"
                f"Fights: {c.get('fight', 0)}")
        except Exception:
            pass

    # -- D-11 live meters (mainline pbp_visual_sim parity) -------------

    def _push_momentum(self, side, weight):
        """Recent-events momentum deque (mainline _push_momentum)."""
        if side in self._mom:
            self._mom[side].append(weight)

    def _tension_add(self, label, points):
        """Log an in-game moment as a live intensity contributor."""
        try:
            self._tension_live.append({"label": label,
                                       "points": round(float(points), 1)})
            if len(self._tension_live) > 12:
                self._tension_live.pop(0)
        except Exception:
            pass

    def _tension_value(self):
        """Current 0-100 intensity: pre-game drivers + live moments."""
        try:
            v = float((self._tension_base or {}).get("tension", 0.0))
            v += sum(float(d.get("points", 0)) for d in self._tension_live)
            return max(0.0, min(100.0, round(v, 1)))
        except Exception:
            return 0.0

    def _update_winprob(self):
        try:
            self._winprob = _calc_winprob(
                self._score["home"], self._score["away"],
                self._period, self._clock,
                self._shots["home"], self._shots["away"])
        except Exception:
            pass

    def _refresh_strips(self, force=False):
        """Repaint win-prob / momentum / tension / matchup strips."""
        try:
            # Lane I perf: meters are opt-in/hidden by default; don't
            # repaint them (or the matchup) on the GUI thread at 1Hz
            # while nobody can see them.
            if not force and not self._strip_widget.isVisible() and \
                    not self._momentum_open and not self._tension_open:
                return
            now = time.monotonic()
            if not force and now - self._last_strip_refresh < 1.0:
                return
            self._last_strip_refresh = now
            with _watch_lock:
                home_name = _watch["home_name"]
                away_name = _watch["away_name"]
                habbr = _watch["home_abbr"] or "HOM"
                aabbr = _watch["away_abbr"] or "AWY"
                sim = _watch["sim"]
            # Win probability (home perspective).
            self._update_winprob()
            p = self._winprob
            self._winprob_bar.setValue(int(round(p * 100)))
            self._winprob_label.setText(f"{habbr} {int(round(p * 100))}%")
            # Momentum.
            # Lane I: sim=None -- the sim thread runs ahead, its
            # momentum tracker is future state. Local deque is fed
            # only by released events.
            r = _momentum_reading(None, self._mom, home_name, away_name)
            frac = max(-1.0, min(1.0, float(r.get("score", 0.0)) / 100.0))
            self._mom_bar.setValue(int(round(50 + frac * 50)))
            lbl = r.get("label", "")
            drv = (r.get("drivers") or [""])[0]
            self._momentum_label.setText((lbl + (f" — {drv}" if drv else ""))
                                         or "Even")
            if self._momentum_open:
                self._render_momentum_panel()
            # Tension.
            v = self._tension_value()
            col = _tension_color(v)
            self._tension_label.setText(
                f'<span style="color:{col}">●</span> '
                f"{_tension_mood(v)} {v:.1f}")
            if self._tension_open:
                self._render_tension_panel()
            # Matchup / shadowing indicator (throttled ~5s).
            if force or now - self._matchup_tick > 5.0:
                self._matchup_tick = now
                self._refresh_matchup()
        except Exception as e:
            print(f"[watch] strips failed: {e}")

    def _render_momentum_panel(self):
        """Drivers + AI risk appetite (mainline _render_momentum_panel)."""
        try:
            with _watch_lock:
                home_name = _watch["home_name"]
                away_name = _watch["away_name"]
                habbr = _watch["home_abbr"] or "HOM"
                aabbr = _watch["away_abbr"] or "AWY"
                sim = _watch["sim"]
            r = _momentum_reading(None, self._mom, home_name, away_name)
            lines = []
            for d in (r.get("drivers") or [])[:6]:
                lines.append(f"• {d}")
            if not (r.get("drivers") or []):
                lines.append("No momentum drivers yet — play some hockey.")
            try:
                lines.append(
                    f"AI risk appetite — {habbr} "
                    f"{r.get('risk_home', 1.0):.2f} / {aabbr} "
                    f"{r.get('risk_away', 1.0):.2f} "
                    f"(moves goalie-pull timing, never conversion)")
            except Exception:
                pass
            self._momentum_panel.setText("<br>".join(lines))
        except Exception:
            pass

    def _toggle_momentum_panel(self):
        self._momentum_open = not self._momentum_open
        if self._momentum_open:
            self._render_momentum_panel()
            self._momentum_panel.show()
        else:
            self._momentum_panel.hide()

    def _render_tension_panel(self):
        """Intensity drivers, hottest first (mainline parity)."""
        try:
            drivers = (list((self._tension_base or {}).get("drivers", []))
                       + list(self._tension_live))
            drivers.sort(key=lambda d: -abs(float(d.get("points", 0) or 0)))
            if not drivers:
                self._tension_panel.setText("No intensity data for this game.")
                return
            rows = []
            for d in drivers[:14]:
                pts = float(d.get("points", 0) or 0)
                col = TOKENS["orange"] if pts > 0 else TOKENS["good_light"]
                sign = "+" if pts > 0 else ""
                rows.append(
                    f'<span style="color:{col}"><b>{sign}{pts:g}</b></span> '
                    f"{d.get('label', '')}")
            self._tension_panel.setText("<br>".join(rows))
        except Exception:
            pass

    def _toggle_tension_panel(self):
        self._tension_open = not self._tension_open
        if self._tension_open:
            self._render_tension_panel()
            self._tension_panel.show()
        else:
            self._tension_panel.hide()

    def _refresh_matchup(self):
        """Presented-state matchup readout (lane I).

        Was: matchups.current_matchup(sim) -- the sim thread runs
        ahead, so it showed lines from the future. Now derived from
        the presented snapshot: strength + who has the puck.
        """
        try:
            snap = self._skate or {}
            home_ids = snap.get("on_ice_home") or []
            away_ids = snap.get("on_ice_away") or []
            if not home_ids and not away_ids:
                self._matchup_label.setText("Matchup: –")
                return
            with _watch_lock:
                ha = _watch["home_abbr"] or "HOM"
                aa = _watch["away_abbr"] or "AWY"
                meta = _watch["id_meta"]
            self._puck_mode = snap.get("puck_mode", "carrier")
            poss = snap.get("possession_player")
            carrier_team = None
            if poss is not None:
                carrier_team = meta.get(str(poss), {}).get("team")
            poss_txt = ""
            if carrier_team == 0:
                poss_txt = f" · {ha} puck"
            elif carrier_team == 1:
                poss_txt = f" · {aa} puck"
            self._matchup_label.setText(
                f"{len(away_ids)}v{len(home_ids)}{poss_txt}")
            style_text(self._matchup_label)
        except Exception:
            pass

    # -- D-11 in-game tactics whiteboard (mainline pbp_visual_sim parity) --

    def _my_tac_team(self):
        """The user's club in this game, or None when two others play."""
        try:
            with _watch_lock:
                home, away = _watch["home"], _watch["away"]
            gm = _resolve_gm(self.game)
            user_team = safe_call(lambda: getattr(gm, "user_team", None),
                                  None, context="watch/tactics:user_team")
            un = _team_name(user_team)
            if un and un not in ("?", ""):
                if un == _team_name(home):
                    return home
                if un == _team_name(away):
                    return away
        except Exception:
            pass
        return None

    def _opp_tac_team(self):
        my = self._my_tac_team()
        with _watch_lock:
            home, away = _watch["home"], _watch["away"]
        return away if my is home else home

    def _tac_ctx(self):
        """In-game context for the coach's response: losing big = dry spell."""
        ctx = {"win_pct": 0.5, "losing_streak": 0}
        try:
            my = self._my_tac_team()
            with _watch_lock:
                home = _watch["home"]
            hs, aws = self._score["home"], self._score["away"]
            diff = (hs - aws) if my is home else (aws - hs)
            if diff <= -2:
                ctx["losing_streak"] = 3
        except Exception:
            pass
        return ctx

    def _clear_tac(self):
        clear_layout(self._tac_layout)

    def _refresh_tactics_tab(self):
        """Rebuild the whiteboard (mainline _refresh_tactics_tab parity)."""
        self._clear_tac()
        try:
            import tactics as _tx
        except Exception:
            lbl = QLabel("Tactics unavailable.")
            style_text(lbl, "muted2")
            self._tac_layout.addWidget(lbl)
            return
        my, opp = self._my_tac_team(), self._opp_tac_team()
        if my is None:
            with _watch_lock:
                live = _watch["home"] is not None
            lbl = QLabel("Your club isn't playing in this game." if live else
                         "No live game — start one from the Visual tab.")
            style_text(lbl, "muted2")
            self._tac_layout.addWidget(lbl)
            return
        try:
            _tx.ensure_team_tactics(my)
            if opp is not None:
                _tx.ensure_team_tactics(opp)
        except Exception:
            pass
        my_abbr = _abbr(_team_name(my))
        control = safe_call(lambda: _tx.get_tactics_control(my), "coach",
                            context="watch/tactics:control")

        hdr = QHBoxLayout()
        title = QLabel("Tactics")
        style_text(title, "good_light", 14, "bold")
        hdr.addWidget(title)
        hdr.addStretch()
        badge = QLabel("You call it" if control == "gm"
                       else "COACH IN CONTROL")
        if control == "gm":
            style_text(badge, "gold", None, "bold")
        else:
            style_text(badge, "muted", None, "bold")
        hdr.addWidget(badge)
        self._tac_layout.addLayout(hdr)

        wb = QLabel(f"{my_abbr} — YOUR WHITEBOARD")
        style_text(wb, None, None, "bold")
        self._tac_layout.addWidget(wb)

        cur = safe_call(lambda: _tx.team_tactics(my), {},
                        context="watch/tactics:current") or {}
        for cat, short, attr in _TAC_CATS:
            catalog = getattr(_tx, attr, {}) or {}
            row = QHBoxLayout()
            lab = QLabel(short)
            style_text(lab, "muted", None, "bold")
            lab.setFixedWidth(70)
            row.addWidget(lab)
            names = [v.get("name", k) for k, v in catalog.items()]
            key_of = {v.get("name", k): k for k, v in catalog.items()}
            combo = QComboBox()
            combo.addItems(names)
            shown_key = self._tac_pending.get(cat, cur.get(cat))
            shown_name = catalog.get(shown_key, {}).get("name")
            if shown_name in names:
                combo.blockSignals(True)
                combo.setCurrentText(shown_name)
                combo.blockSignals(False)
            combo.currentTextChanged.connect(
                lambda _t, c=cat, ko=key_of, cb=combo:
                self._on_tac_pick(c, ko, cb))
            row.addWidget(combo, 1)
            self._tac_layout.addLayout(row)

        fam = float(safe_call(lambda: getattr(my, "tactics_familiarity", 85),
                              85, context="watch/tactics:familiarity") or 85)
        fl = QLabel(f"Familiarity {fam:.0f}% — changes take effect live "
                    f"(new reads are messy mid-game).")
        style_text(fl, "muted", 12)
        fl.setWordWrap(True)
        self._tac_layout.addWidget(fl)
        try:
            ident = " / ".join(_tx.describe_team_tactics(my))
        except Exception:
            ident = ""
        if ident:
            il = QLabel(ident)
            il.setWordWrap(True)
            style_text(il, None, 12)
            self._tac_layout.addWidget(il)
        if self._tac_response_text:
            rl = QLabel(self._tac_response_text)
            rl.setWordWrap(True)
            style_text(rl, "gold", 12, None, italic=True)
            self._tac_layout.addWidget(rl)

        brow = QHBoxLayout()
        if control == "coach" and self._tac_pending:
            for label, fn in (("Suggest", self._on_tac_suggest),
                              ("Enforce", self._on_tac_enforce),
                              ("Take over", self._on_tac_takeover)):
                b = QPushButton(label)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(fn)
                brow.addWidget(b)
        elif control == "gm":
            b = QPushButton("Hand back")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip("Give the whiteboard back to your head coach")
            b.clicked.connect(self._on_tac_handback)
            brow.addWidget(b)
        brow.addStretch()
        self._tac_layout.addLayout(brow)

        # Opponent (AI) systems, read-only.
        if opp is not None:
            sep = QFrame()
            sep.setFrameShape(QFrame.HLine)
            self._tac_layout.addWidget(sep)
            oh = QLabel(f"{_abbr(_team_name(opp))} — OPPONENT (AI)")
            style_text(oh, "good_light", None, "bold")
            self._tac_layout.addWidget(oh)
            ocur = safe_call(lambda: _tx.team_tactics(opp), {},
                             context="watch/tactics:opp_current") or {}
            for cat, short, attr in _TAC_CATS:
                catalog = getattr(_tx, attr, {}) or {}
                val = catalog.get(ocur.get(cat), {}).get("name", "--")
                row = QHBoxLayout()
                lab = QLabel(short)
                style_text(lab, "muted", None, "bold")
                lab.setFixedWidth(70)
                row.addWidget(lab)
                row.addWidget(QLabel(val), 1)
                self._tac_layout.addLayout(row)
            ofam = float(safe_call(
                lambda: getattr(opp, "tactics_familiarity", 85), 85,
                context="watch/tactics:opp_familiarity") or 85)
            cname = ""
            try:
                for stf in getattr(opp, "staff", []) or []:
                    role = getattr(getattr(stf, "role", None), "value", "")
                    if "Head Coach" in str(role):
                        cname = getattr(stf, "full_name", "")
                        break
            except Exception:
                pass
            ol = QLabel(f"Familiarity {ofam:.0f}%"
                        + (f" — coached by {cname}" if cname else ""))
            style_text(ol, "muted", 12)
            ol.setWordWrap(True)
            self._tac_layout.addWidget(ol)
        self._tac_layout.addStretch()

    def _on_tac_pick(self, cat, key_of, combo):
        try:
            import tactics as _tx
            my = self._my_tac_team()
            if my is None:
                return
            key = key_of.get(combo.currentText())
            if not key:
                return
            cur = safe_call(lambda: _tx.team_tactics(my).get(cat), None,
                            context="watch/tactics:pick_current")
            if key == cur:
                self._tac_pending.pop(cat, None)
            elif safe_call(lambda: _tx.get_tactics_control(my), "coach",
                           context="watch/tactics:pick_control") == "gm":
                # GM owns the whiteboard: applies live, mid-game.
                _tx.set_team_system(my, cat, key, mid_game=True)
                self._tac_pending.pop(cat, None)
                self._tac_response_text = ""
            else:
                self._tac_pending[cat] = key
            self._refresh_tactics_tab()
        except Exception as e:
            print(f"[watch] tac pick failed: {e}")

    def _on_tac_suggest(self):
        try:
            import reputation_system as _rs
            my = self._my_tac_team()
            if not self._tac_pending or my is None:
                return
            res = _rs.suggest_tactics_to_coach(my, dict(self._tac_pending),
                                               self._tac_ctx(), mid_game=True)
            if (res or {}).get("applied"):
                self._tac_pending.clear()
            self._tac_response_text = (res or {}).get("text", "")
            self._refresh_tactics_tab()
        except Exception as e:
            print(f"[watch] tac suggest failed: {e}")

    def _on_tac_enforce(self):
        try:
            import reputation_system as _rs
            my = self._my_tac_team()
            if not self._tac_pending or my is None:
                return
            ans = modal.question(
                self, "Enforce Tactics",
                "Overrule your head coach and enforce these systems right "
                "now? He won't forget it.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
            res = _rs.enforce_tactics(my, dict(self._tac_pending),
                                      self._tac_ctx(), mid_game=True)
            if (res or {}).get("applied"):
                self._tac_pending.clear()
            self._tac_response_text = (res or {}).get("text", "")
            self._refresh_tactics_tab()
        except Exception as e:
            print(f"[watch] tac enforce failed: {e}")

    def _on_tac_takeover(self):
        try:
            import reputation_system as _rs
            import tactics as _tx
            my = self._my_tac_team()
            if my is None:
                return
            ans = modal.question(
                self, "Take Over Tactics",
                "Take the whiteboard from your head coach? You run the "
                "systems from here on, in later games too, until you hand "
                "it back.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
            res = _rs.take_over_tactics(my, self._tac_ctx())
            if (res or {}).get("changed"):
                for cat, key in list(self._tac_pending.items()):
                    _tx.set_team_system(my, cat, key, mid_game=True)
                self._tac_pending.clear()
            self._tac_response_text = (res or {}).get("text", "")
            self._refresh_tactics_tab()
        except Exception as e:
            print(f"[watch] tac takeover failed: {e}")

    def _on_tac_handback(self):
        try:
            import reputation_system as _rs
            my = self._my_tac_team()
            if my is None:
                return
            res = _rs.hand_back_tactics(my)
            self._tac_response_text = (res or {}).get("text", "")
            self._refresh_tactics_tab()
        except Exception as e:
            print(f"[watch] tac handback failed: {e}")

    def _apply_camera(self):
        try:
            if self._follow_player_pid and self._follow_player_pid in self._dots:                # Follow a specific player (click-to-follow).
                item = self._dots[self._follow_player_pid]
                px, py = item.pos().x(), item.pos().y()
                self._view.fitInView(QRectF(px - 45, py - 30, 90, 60),
                                     Qt.KeepAspectRatio)
            elif self._follow_puck and self._skate:
                px, py = self._skate.get("puck", (100.0, 42.5))
                self._view.fitInView(QRectF(px - 45, py - 30, 90, 60),
                                     Qt.KeepAspectRatio)
            else:
                # Beta9 perf: fitInView on every pump (10Hz) with the
                # same rect/viewport re-lays-out the whole scene.
                sig = (self._view.viewport().size().width(),
                       self._view.viewport().size().height())
                if getattr(self, "_cam_sig", None) != sig:
                    self._cam_sig = sig
                    self._view.fitInView(QRectF(-5, -5, RINK_L + 10,
                                               RINK_W + 10),
                                         Qt.KeepAspectRatio)
        except Exception:
            pass

    def _on_tab_changed(self, idx):
        try:
            name = self._tabs.tabText(idx)
            if "Chart" in name:
                self._render_chart()
                self._chart_view.fitInView(
                    QRectF(-5, -5, RINK_L + 10, RINK_W + 10),
                    Qt.KeepAspectRatio)
            elif "Box" in name:
                self._render_box(force=True)
            elif "Tactics" in name:
                self._refresh_tactics_tab()
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Side panels only when they don't squeeze the rink.
        wide = event.size().width() >= 1080
        for panel in (getattr(self, "_side_home", None),
                      getattr(self, "_side_away", None)):
            if panel is not None:
                panel.setVisible(wide)
        self._apply_camera()

    # -- pump: drain the sim queue on the GUI thread ------------------

    def _sim_to_end(self):
        """Sim-to-end: consume the rest of the game instantly.

        Mainline PBPVisualSim._sim_to_end parity: wait for the sim, then
        consume everything with no pacing/beats until the game ends.
        """
        if not self._watching or self._finished:
            return
        self._paused = False
        self._fast_forward = True
        self._suppress_beats = True
        self._btn_simend.setEnabled(False)
        self._btn_simend.setText("Fast-forwarding…")
        self._status.setText("Fast-forwarding to the final whistle…")
        self._set_coach_enabled(False)
        self._sync_pace()  # don't wait for the next render tick
        if not self._pump_timer.isActive():
            self._pump_timer.start()

    def _pump(self):
        """Drain sim queue into the pending buffer; feed/release by clock.

        Beta11 lane G: this no longer renders at the latest fed t.
        Events are buffered, fed into the physics engine a lookahead
        window ahead of the presentation clock (budgeted so one pump
        can never block the GUI for seconds), and released to
        ticker/text/banner/score only when the clock reaches them --
        so every clock on screen tells the same time.
        """
        if self._paused and not self._fast_forward:
            return
        now = time.monotonic()
        with _watch_lock:
            q = _watch["queue"]
            sim_done = _watch["done"]
        if q is None:
            self._pump_timer.stop()
            return
        # Drain whatever the sim thread has produced (cheap: dicts only).
        try:
            for _ in range(4000):
                try:
                    ev = q.get_nowait()
                except queue.Empty:
                    break
                if not isinstance(ev, dict):
                    continue
                t = ev.get("t")
                if isinstance(t, (int, float)) and t == t:
                    self._max_event_t = max(self._max_event_t, float(t))
                else:
                    ev = dict(ev)
                    ev["t"] = self._max_event_t
                self._pending.append(ev)
        except Exception as e:
            print(f"[watch] pump drain failed: {e}")
        if self._fast_forward:
            self._present_t = self._max_event_t
        # Feed ahead (bounded work per tick).
        if self._physics is not None:
            fed = 0
            limit = self._present_t + PRESENT_LOOKAHEAD
            budget = (PRESENT_FEED_BUDGET * 40 if self._fast_forward
                      else PRESENT_FEED_BUDGET)
            while self._feed_i < len(self._pending) and fed < budget:
                ev = self._pending[self._feed_i]
                if not self._fast_forward and \
                        float(ev.get("t") or 0.0) > limit:
                    break
                self._physics.feed(ev)
                self._feed_i += 1
                fed += 1
        else:
            self._feed_i = len(self._pending)
        # Beta12 lane A: feed the sync scheduler every non-skate event
        # as it arrives; it alone decides when a commentary line may
        # release (visual start + previous visual complete + dwell).
        if self._sync is not None and not self._fast_forward:
            fresh = [ev for ev in self._pending[self._sync_fed_i:]
                     if ev.get("type") != "skate"]
            if fresh:
                self._sync.extend(fresh)
            self._sync_fed_i = len(self._pending)
        # Release events the presentation clock has reached.
        try:
            while self._release_i < len(self._pending):
                ev = self._pending[self._release_i]
                if not self._fast_forward and \
                        float(ev.get("t") or 0.0) > self._present_t:
                    break
                if not self._fast_forward and self._sync is not None \
                        and ev.get("type") != "skate":
                    # Commentary gate: only release in sync order.
                    if not self._sync_ready or \
                            self._sync_ready[0] is not ev:
                        break
                    self._sync_ready.popleft()
                self._release_i += 1
                et = ev.get("type")
                if et == "skate":
                    if self._physics is None or \
                            not self._physics.available:
                        # Raw fallback: ease toward authoritative spots.
                        self._skate = ev
                        self._targets = {
                            str(k): (float(v[0]), float(v[1]))
                            for k, v in (ev.get("positions") or {}).items()}
                        if ev.get("puck"):
                            self._puck_target = (float(ev["puck"][0]),
                                                 float(ev["puck"][1]))
                        poss = ev.get("possession_player")
                        self._carrier_pid = (str(poss)
                                             if poss is not None else None)
                        self._render_skate(ev)
                    continue
                # FF presents the story: priority highlights plus
                # the legacy highlight types (penalty/hit/icing/
                # offside sit below the 85 flush threshold but were
                # always presented in sim-to-end).
                if self._fast_forward and not _is_highlight_ev(ev) \
                        and et not in _HIGHLIGHT_TYPES \
                        and int(ev.get("commentary_priority") or 0) < 70 \
                        and et != "game_end":
                    # Sim-to-end: skip the 7k text appends, NOT the
                    # accounting.  Skipping _handle_event wholesale
                    # was beta22 defect 1: shots/saves during FF
                    # never reached the header/box ledger, while
                    # Three Stars read full game_stats (16-8 header
                    # vs 35/24 SA).  Account every event; present
                    # only highlights.
                    self._account_event(ev)
                    continue
                if self._physics is not None:
                    self._physics.note_released(ev)
                self._handle_event(ev)
        except Exception as e:
            print(f"[watch] pump release failed: {e}")
        # Compact the consumed prefix occasionally.
        if self._release_i > 2000 and self._feed_i >= self._release_i:
            del self._pending[:self._release_i]
            self._feed_i -= self._release_i
            self._sync_fed_i = max(0, self._sync_fed_i - self._release_i)
            self._release_i = 0
        self._render_scorebug()
        self._update_banner()
        self._refresh_strips()
        if self._btn_stats.isChecked():
            self._update_stats_overlay()
        if (self._tabs.currentIndex() == self._box_tab_index and
                now - self._last_box_refresh > 2.0):
            self._last_box_refresh = now
            self._render_box()
        if sim_done and q.empty() and \
                self._release_i >= len(self._pending) and \
                self._present_t >= self._max_event_t - 0.01:
            self._finish()

    def _account_event(self, ev):
        """Book ev into the ledger and rebind aliased dicts.

        Ledger.score is replaced (not mutated) on score events, so
        rebind _score after every account; shots/counts/events are
        mutated in place and stay aliased.
        """
        if getattr(self, "_ledger", None) is None:
            self._ledger = WatchLedger(
                getattr(self, "_home_name", ""),
                getattr(self, "_away_name", ""))
            self._released_events = self._ledger.events
            self._presented_counts = self._ledger.counts
            self._shots = self._ledger.shots
        self._ledger.home_name = self._ledger.home_name or \
            getattr(self, "_home_name", "")
        self._ledger.away_name = self._ledger.away_name or \
            getattr(self, "_away_name", "")
        self._ledger.account(ev)
        self._score = self._ledger.score
        if ev.get("type") == "game_end":
            self._period = ev.get("period", 3)
            self._clock = 0

    def _handle_event(self, ev):
        et = ev.get("type")
        self._account_event(ev)
        # Beta15 lane B: a released stoppage kills the puck trail and
        # the carrier ring NOW, before the faceoff reset re-spots the
        # puck -- the old trail joined the two spots across the rink.
        if et in _STOPPAGE_TYPES:
            self._clear_trail()
            self._ring_pid = None
            if getattr(self, "_carrier_ring", None) is not None:
                self._carrier_ring.hide()
        # Beta13 ledger rule, pass-3 form: presented score/shots move
        # ONLY when the announcing event is accounted (above), in
        # this same pump tick as ticker/LATEST/banner -- one atomic
        # transaction, one ledger (native_ui.watch_ledger).
        if et == "game_end":
            return
        # D-11: live meters (mainline pbp_visual_sim parity).
        try:
            hn, an = self._home_name, self._away_name
            if et in ("shot", "missed_shot", "blocked_shot"):
                side = _side_of(ev.get("attacking_team"), hn, an)
                if side:
                    self._push_momentum(side, 1)
            elif et == "goal":
                side = _side_of(ev.get("scoring_team"), hn, an)
                if side:
                    self._push_momentum(side, 3)
            elif et == "fight":
                # Real sim fields: player / opponent / team (instigator's).
                side = _side_of(ev.get("team"), hn, an)
                if side:
                    self._push_momentum(side, 2)
                a = _player_name(ev.get("player"))
                b = _player_name(ev.get("opponent"))
                versus = f": {a} vs {b}" if b != "Unknown" else f": {a}"
                self._tension_add(f"Fight{versus}", 6.0)
            elif et == "hit" and ev.get("result") == "turnover_caused":
                self._tension_add(
                    f"Big hit: {_player_name(ev.get('hitting_player'))} on "
                    f"{_player_name(ev.get('target_player'))}", 3.0)
            elif et == "penalty":
                try:
                    mins = int(ev.get("minutes", 0) or 0)
                except Exception:
                    mins = 0
                if mins >= 5:
                    self._tension_add(
                        f"Major penalty: {_player_name(ev.get('player'))}",
                        4.0)
        except Exception:
            pass
        # Accounted in _account_event (ledger.events/counts); this
        # path is presentation only.
        text, big = _event_text(ev)
        # Beta12 lane A/B: centre commentary updates on EVERY released
        # line.  Beta11 set the ticker only for highlights, so it held
        # "Puck drop..." for 36 wall-s and "Offside." for 16+ while
        # LATEST/clock moved on (qa_beta12_laneB) -- three speeds on
        # one screen.  Release is now sync-gated with a readable
        # dwell, so per-line ticker updates cannot strobe.
        plain_ticker = _plain_no_clock(text)
        if plain_ticker:
            self._ticker.setText(plain_ticker)
        if _is_highlight_ev(ev) or big:
            if et in ("hit", "goal") and self._puck_target:
                self.fx_burst(*self._puck_target)
            # Big-moment beat: slow the presentation clock, never
            # freeze it (the old pump hold froze the frame for up to
            # 2.5s, then lurched -- a core choppiness source).
            if not self._suppress_beats:
                if et == "goal":
                    self._slow_factor, dur = 0.35, 1.6
                elif et in ("fight", "penalty_shot"):
                    self._slow_factor, dur = 0.5, 1.0
                elif et in _PACE:
                    self._slow_factor, dur = 0.55, _PACE[et]
                else:
                    self._slow_factor, dur = 0.7, 0.5
                self._slow_until = time.monotonic() + dur
        # Text feed (skip raw skate noise).
        plain = _plain_no_clock(text)
        if plain and et != "skate":
            self._released_texts.append(plain)
        bar = self._text_feed.verticalScrollBar()
        near_bottom = (bar.value() >= bar.maximum() - 60)
        self._text_feed.append(text)
        if near_bottom:
            bar.setValue(bar.maximum())
        self._text_count += 1

    def _finish(self):
        self._pump_timer.stop()
        try:
            self._render_timer.stop()
        except Exception:
            pass
        self._finished = True
        self._paused = False
        self._btn_pause.setEnabled(False)
        self._set_coach_enabled(False)
        self._btn_start.setEnabled(True)
        self._btn_simend.setEnabled(False)
        record_finished_game()      # before anything here reads the result
        with _watch_lock:
            a, h = _watch["away_abbr"], _watch["home_abbr"]
            alert = _watch["finish_alert"]
            _watch["finish_alert"] = None
        self._ticker.setText(f"Final: {a} {self._score['away']} — "
                             f"{self._score['home']} {h}")
        if alert:
            # OBS-3: something failed loudly -- the game was either left
            # un-recorded on purpose (advance the day to re-sim it) or
            # recorded but NOT flagged watched (do NOT advance blindly).
            # The alert message itself carries the correct guidance; no
            # hardcoded suffix is appended because the two cases need
            # opposite advice.
            style_text(self._status, "danger_light", 13, "bold")
            self._status.setText(alert)
            self._ticker.setText("⚠️ " + alert)
            try:
                modal.warning(self, "Watch: game attention needed",
                                    alert)
            except Exception:
                pass
        else:
            style_text(self._status, "muted2", 12)
            self._status.setText("Game complete — result recorded. "
                                 "Open the Box Score tab for the full recap.")
        # Pass 3 ledger reconciliation: header/box/stars must tell
        # one story.  Any ledger-vs-game_stats mismatch is degraded
        # (badge-visible) and named in the status line, never two
        # silent truths (beta22: 16-8 header vs 35/24 SA).
        try:
            with _watch_lock:
                _sim = _watch["sim"]
                _meta = dict(_watch["id_meta"])
            _gs = _normalize_gs(safe_call(
                lambda: getattr(_sim, "game_stats", None), {},
                context="watch/finish:game_stats") or {})
            _problems = _ledger_reconcile(
                self._ledger, _gs, _meta, went_to_shootout=bool(
                    getattr(_sim, "went_to_shootout", False))) \
                if _gs else []
            if _problems:
                from native_ui.degraded import report_degraded
                report_degraded("watch/ledger-reconcile")
                print("[watch] ledger reconcile mismatch: "
                      + "; ".join(_problems))
                if not alert:
                    self._status.setText(
                        "Game complete — result recorded. ⚠ Watch "
                        "stats mismatch: " + "; ".join(_problems))
        except Exception as e:
            print(f"[watch] ledger reconcile failed: {e}")
        self._show_three_stars()
        self._render_box(force=True)

    # -- rendering ----------------------------------------------------


    # -- letterbox side panels / scorebug identity (density pass) -----
    def _make_side_panel(self, tag):
        frame = QFrame()
        frame.setObjectName("panel")
        frame.setFixedWidth(164)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(9, 7, 9, 7)
        lay.setSpacing(3)
        head = QLabel(tag)
        head.setObjectName("panel-title")
        # Pass9 footage defect: fixed 164px panel clipped the chip+name
        # head to "Toronto Maple"/"Florida Panther" (idle + live).
        # Wrap instead of clip; panel width (rink squeeze) unchanged.
        head.setWordWrap(True)
        lay.addWidget(head)
        body = QLabel("—")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        style_text(body, "text_soft", 12.5)
        lay.addWidget(body, 1)
        frame._head, frame._body = head, body
        return frame

    def _lineup_rows(self, team):
        """Pregame unit = the unit the sim will actually dress.

        Was top-by-OVR: showed two RDs as the "top pair", listed
        injured players, and named a goalie who wasn't the G1
        starter. Now mirrors spatial engine selection: lineup
        slots (LW1/C1/RW1, D1/D2, G1) when eligible, else the
        best healthy player at that role."""
        from .base import _ovr, _pos
        from .lineup_source import normalize_lineup, dress_eligible
        roster = list(getattr(team, "roster", []) or []) if team else []
        if not roster:
            return "No roster loaded."
        slots = normalize_lineup(getattr(team, "lineup", None) or {})

        def eligible(p):
            return p is not None and dress_eligible(p) and not (
                getattr(p, "suspension_games_remaining", 0) or 0) \
                and not getattr(p, "season_ineligible", False)

        def pool(roles):
            return sorted((p for p in roster
                           if eligible(p) and _pos(p).upper() in roles),
                          key=_ovr, reverse=True)

        used = set()

        def pick(slot, roles):
            p = slots.get(slot)
            if eligible(p) and id(p) not in used:
                used.add(id(p))
                return p
            for c in pool(roles):
                if id(c) not in used:
                    used.add(id(c))
                    return c
            return None

        units = [
            ("LINE 1", [pick("LW1", ("LW", "F")), pick("C1", ("C", "F")),
                        pick("RW1", ("RW", "F"))]),
            ("PAIR 1", [pick("D1", ("LD", "D")), pick("D2", ("RD", "D"))]),
            ("STARTING GOALIE", [pick("G1", ("G", "GOALIE"))]),
        ]
        lines = []
        from .spice import html_ovr_pill, html_pill, html_pos_pill
        _tc = {}
        try:
            from native_ui.team_colors import colors as _colors
            _tc = _colors(getattr(team, "team_name", "") or "")
        except Exception:
            pass
        for label, players in units:
            players = [p for p in players if p is not None]
            if not players:
                continue
            lines.append(f"<b style='color:{TOKENS['muted2']}'>{label}</b>")
            for p in players:
                _num = getattr(p, "jersey_number", None)
                _chip = (html_pill(f"#{_num}",
                                   _tc.get("primary", "#263449"),
                                   _tc.get("on_primary", "#fff")) + " "
                         if _num else "")
                lines.append(
                    f"{_chip}{html_pos_pill(_pos(p))} "
                    f"<b style='color:{TOKENS['text_strong']}'>"
                    f"{getattr(p, 'full_name', '?')}</b> "
                    f"{html_ovr_pill(_ovr(p))}")
        return "<br>".join(lines) or "No eligible lineup."

    def _on_ice_rows(self, side):
        """Live on-ice unit HTML for side 0=home/1=away, or None.

        Carrier highlighted; goalie last. From the presented snapshot
        + id_meta, so it always matches the tokens on the ice.
        """
        snap = self._skate or {}
        positions = snap.get("positions") or {}
        if not positions:
            return None
        with _watch_lock:
            meta = _watch["id_meta"]
        carrier = str(snap.get("possession_player") or "")
        rows = []
        for pid in positions:
            m = meta.get(str(pid), {})
            if m.get("team") != side:
                continue
            rows.append((bool(m.get("goalie")), str(pid), m))
        if not rows:
            return None
        rows.sort(key=lambda r: (r[0], r[2].get("name", "")))
        lines = [f"<b style='color:{TOKENS['muted2']}'>ON ICE</b>"]
        for goalie, pid, m in rows:
            nm = m.get("name", "?")
            surname = nm.split()[-1] if nm else "?"
            num = m.get("jersey") or ""
            tag = " G" if goalie else ""
            from .spice import html_pill, html_pos_pill
            _gtag = (" " + html_pos_pill("G")) if goalie else ""
            if pid == carrier:
                lines.append(
                    f"<span style='color:{TOKENS['gold']}'>●</span> "
                    f"{html_pill('PUCK', '#e8b34b', '#1a1205')} "
                    f"<b style='color:{TOKENS['gold']}'>{num} {surname}</b>"
                    f"{_gtag}")
            else:
                lines.append(f"&nbsp;&nbsp;{num} {surname}{_gtag}")
        # Polish lane 4: pulled goalie used to vanish silently (6
        # skaters, no goalie row).  Same derived net-empty state as
        # the scorebug pill, so panel/pill/tokens always agree.
        _en = _derive_net_empty(
            positions, snap.get("on_ice_home") or [],
            snap.get("on_ice_away") or [], meta)[side]
        _en = _en or bool(snap.get(
            "goalie_pulled_home" if side == 0 else "goalie_pulled_away"))
        if _en and not any(r[0] for r in rows):
            from .spice import html_pill
            lines.append(
                f"{html_pill('EN', '#b91c1c', '#ffffff')} "
                f"<b style='color:{TOKENS['danger']}'>"
                f"net empty — goalie pulled</b>")
        return "<br>".join(lines)

    def _fill_side_panel(self, panel, team, name, live_stats="",
                         side=None):
        from native_ui.team_colors import colors, chip_text
        c = colors(name)
        # Lane I perf: setStyleSheet forces a style repolish; only
        # when the team (colour) actually changes.
        if getattr(panel, "_panel_color", None) != c['primary']:
            panel._panel_color = c['primary']
            panel.setStyleSheet(
                f"QFrame#panel {{ border-top: 3px solid {c['primary']}; }}")
        head = chip_text(name) if name else "—"
        if panel._head.text() != head:
            panel._head.setText(head)
        w = getattr(team, "wins", 0) or 0
        l = getattr(team, "losses", 0) or 0
        otl = getattr(team, "ot_losses", 0) or 0
        rec = f"<b style='color:{TOKENS['text_strong']}'>{w}-{l}-{otl}</b>"
        div = getattr(team, "division", "") or ""
        if div:
            rec += f" <span style='color:{TOKENS['muted2']}'>{div}</span>"
        on_ice = self._on_ice_rows(side) if side is not None else None
        body = rec + live_stats + "<br><br>" + \
            (on_ice or self._lineup_rows(team))
        if getattr(panel, "_body_html", None) != body:
            panel._body_html = body
            panel._body.setText(body)

    def _matchup_teams(self):
        """(home_team, away_team, home_name, away_name) live or next game."""
        gm = _resolve_gm(self.game)
        with _watch_lock:
            home, away = _watch.get("home"), _watch.get("away")
            hn, an = _watch.get("home_name", ""), _watch.get("away_name", "")
        if home is not None and away is not None and hn:
            return home, away, hn, an
        entry = _next_game(self.game)
        if entry:
            hn = _team_name(entry.get("home_team"))
            an = _team_name(entry.get("away_team"))
            return (_team_obj(entry.get("home_team"), gm),
                    _team_obj(entry.get("away_team"), gm), hn, an)
        return None, None, "", ""

    def _refresh_matchup_panels(self, live=False):
        try:
            home, away, hn, an = self._matchup_teams()
            if not hn:
                return
            sh = getattr(self, "_shots", {"home": 0, "away": 0})
            def stats(side):
                if not live:
                    return ""
                return (f"<br>Goals <b style='color:{TOKENS['text_strong']}'>"
                        f"{self._score[side]}</b> · Shots "
                        f"<b style='color:{TOKENS['text_strong']}'>{sh[side]}</b>")
            self._fill_side_panel(self._side_home, home, hn,
                                  stats("home"), side=0 if live else None)
            self._fill_side_panel(self._side_away, away, an,
                                  stats("away"), side=1 if live else None)
            if not live and not self._watching:
                from native_ui.team_colors import chip_text
                self._scorebug.setText(
                    f"{chip_text(an)} &nbsp;@&nbsp; {chip_text(hn)}"
                    f" &nbsp;<span style='color:{TOKENS['muted2']};font-size:13px'>"
                    f"next game</span>")
                self._pbp_strip.setText(
                    "Lineups by overall. Press Watch Next Game — live "
                    "shots, goals and play-by-play land here and in the "
                    "side panels.")
        except Exception as e:
            print(f"[watch] matchup panels failed: {e}")

    def _render_scorebug(self):
        with _watch_lock:
            a, h = _watch["away_abbr"] or "AWY", _watch["home_abbr"] or "HOM"
        s = self._score
        sh = getattr(self, "_shots", {"home": 0, "away": 0})
        pill = f"   [{self._strength}]" if getattr(
            self, "_strength", "") else ""
        from native_ui.team_colors import colors
        with _watch_lock:
            _hn, _an = _watch.get("home_name", ""), _watch.get("away_name", "")
        ca, ch = colors(_an), colors(_hn)
        def _chip(abbr, c):
            return (f"<span style='background:{c['primary']};"
                    f"color:{c['on_primary']};font-weight:800;'>"
                    f"&nbsp;{abbr}&nbsp;</span>")
        # Pass9: was "TOR 0 @ 0 FLA" (@ between the scores, ambiguous
        # which score was whose); now "TOR 0 @ FLA 0".
        bug = (f"{_chip(a, ca)} <b>{s['away']}</b> @ {_chip(h, ch)} "
               f"<b>{s['home']}</b> &nbsp;·&nbsp; "
               f"{_period_label(self._period)} "
               f"{_fmt_clock(self._clock)} &nbsp;·&nbsp; "
               f"Shots {sh['away']}–{sh['home']}{pill}")
        if bug != getattr(self, "_scorebug_text", None):
            self._scorebug_text = bug
            self._scorebug.setText(bug)
        # Pass11 defect 1: box header used to rebuild only every
        # 2.0 wall-s (~11 game-s at 1x), so its clock lagged the
        # scorebug by up to ~9 game-seconds in the same frame.
        # Header-only text update here (cheap, no table rebuild)
        # keeps both clocks identical every pump tick.
        self._update_box_head()
        now = time.time()
        if now - getattr(self, "_last_panel_refresh", 0) > 1.0:
            self._last_panel_refresh = now
            self._refresh_matchup_panels(live=True)
            try:
                # LATEST strip: released events only. The old code read
                # _watch["events"] (everything the sim thread had
                # produced, incl. the future and raw skate noise), so
                # it showed "P3 0:00 Final" during P1.
                texts = list(getattr(self, "_released_texts", []))[-3:]
                if texts:
                    self._pbp_strip.setText(
                        f"<b style='color:{TOKENS['text_strong']}'>LATEST</b> &nbsp;" +
                        " &nbsp;·&nbsp; ".join(texts[-3:]))
            except Exception as e:
                print(f"[watch] pbp strip failed: {e}")

    def _team_token_colors(self):
        """(home_fill, away_ring) EHM style: home in team colour, away
        white with team-colour ring -- readable even in a colour clash."""
        if getattr(self, "_token_colors", None):
            return self._token_colors
        def _c(name, fallback):
            try:
                if not name:
                    return QColor(fallback)
                from native_ui.team_colors import colors as _colors
                col = QColor(_colors(name)["primary"])
                return col if col.isValid() else QColor(fallback)
            except Exception:
                return QColor(fallback)
        with _watch_lock:
            hn, an = _watch.get("home_name", ""), _watch.get("away_name", "")
        self._token_colors = (_c(hn, TOKENS["accent_dark"]), _c(an, TOKENS["danger"]))
        return self._token_colors

    def _interp_tick(self):
        """60fps presentation clock + direct engine-frame render.

        Beta11 lane G: advance the clock by real wall dt (clamped so a
        GUI hitch cannot lurch), render the physics frame at that
        exact time. No easing chase: the engine already integrates
        accel/jerk-limited motion, and easing toward 10Hz targets was
        sawtooth velocity (lurch, decay, freeze, lurch).
        """
        try:
            now = time.monotonic()
            last = self._present_last_wall
            self._present_last_wall = now
            if not self._watching or self._finished:
                return
            if last is None:
                return
            # Beta12 lane B measured the beta11 clock at 1.92
            # game-s/wall-s vs 6.0 design (3.1x slow) in footage:
            # under GUI/CPU load render ticks starve, and clamping
            # dt at 0.12s threw away most elapsed wall time, so the
            # clock could never achieve its rate no matter the caps.
            # Clamp at 0.35s instead: a starved tick catches up
            # honestly rather than silently presenting in slow
            # motion.  (While paused the tick still refreshes
            # _present_last_wall, so a pause is never caught up.)
            # Beta13: clamp 0.35 -> 0.6s.  Beta13 tester footage ran
            # under VM load ~4.8 (concurrent lanes) with GUI ticks
            # ~600ms: eff. clock 2.75 despite base 4.6, because the
            # 0.35 clamp discarded ~half the elapsed wall time --
            # slow motion by arithmetic.  Starvation model
            # (qa_beta13_laneA): 350ms ticks achieve 95% of design,
            # 700ms ticks collapse to 44% at clamp 0.35.  A 0.6
            # clamp bounds the lurch (~2.8 game-s at base) while
            # keeping the clock honest under load; on an unloaded
            # PC ticks are ~16ms and the clamp never binds.
            dt = min(0.6, max(0.0, now - last))
            self._sync_pace()  # beta16 spatial sim paces with presentation
            if not self._paused and not self._fast_forward and dt > 0:
                factor = self._slow_factor if now < self._slow_until \
                    else 1.0
                if self._sync is not None:
                    # Beta12 lane A: event-driven time-warp.  The sync
                    # scheduler advances present_t (slow in dense
                    # action / while a visual completes, fast through
                    # dead gaps, never past sim production) and hands
                    # back the commentary lines whose visual has
                    # started and whose predecessor has completed.
                    # dwell_speed excludes the slow-mo factor: clock
                    # slows for the moment, words keep user pace
                    # (beta12 dwell inherited 0.22x and compounded).
                    self._present_t, released = self._sync.advance(
                        dt, speed=self._effective_speed() * factor,
                        max_t=self._max_event_t,
                        dwell_speed=self._effective_speed())
                    self._sync_ready.extend(released)
                else:
                    rate = PRESENT_RATE * self._effective_speed() * factor
                    self._present_t = min(
                        self._present_t + dt * rate,
                        max(self._present_t, self._max_event_t))
            phys = self._physics
            if phys is not None and phys.available:
                snap = phys.snapshot_at(self._present_t)
                if snap:
                    self._skate = snap
                    # Beta13: snapshot supplies positions/period/clock
                    # ONLY.  Score is released-ledger state
                    # (_handle_event); copying snap score here flipped
                    # the scorebug ahead of the GOAL line.
                    self._period = snap.get("period", 1)
                    self._clock = snap.get("clock", 0)
                    members = frozenset(snap["positions"].keys())
                    if members != self._snap_members:
                        self._snap_members = members
                        self._render_skate(snap)  # membership/styles
                        # On-ice list lagged the tokens by up to 1s
                        # (panel throttle); a change of personnel
                        # refreshes it now.
                        self._last_panel_refresh = time.time()
                        self._refresh_matchup_panels(live=True)
                    for pid, xy in snap["positions"].items():
                        item = self._dots.get(str(pid))
                        if item is not None:
                            x, y = float(xy[0]), float(xy[1])
                            # Beta12 stride bob (display-only): a
                            # skating token sways across his stride
                            # instead of gliding like a chess piece.
                            # Phase advances with distance travelled,
                            # amplitude scales with speed and vanishes
                            # at rest, so parked men stay put.  Goalies
                            # never bob (polish lane 4: a shuffling /
                            # pulling goalie swayed like a skater).
                            # Engine positions are untouched;
                            # readability pass still runs after this.
                            # Beta13: beta12 amp was tied to per-tick
                            # distance (0.34ft cap ~2px at footage
                            # scale, invisible).  Amp now from wall
                            # speed: cruise ~20 ft/wall-s -> 0.4ft
                            # sway (~2.3px), burst caps 0.55ft; stride
                            # 6 -> 5.2 ft (quicker steps at 4.6x clock).
                            spid = str(pid)
                            prev = self._prev_disp.get(spid)
                            if prev is not None and not getattr(
                                    item, "_goalie", False):
                                dx, dy = x - prev[0], y - prev[1]
                                dist = math.hypot(dx, dy)
                                if 0.02 < dist < 3.0:
                                    phase = self._bob_phase.get(
                                        spid, 0.0) + dist / 5.2 * 6.2832
                                    self._bob_phase[spid] = phase
                                    wall_speed = dist / max(dt, 1e-3) \
                                        if dt > 0 else 0.0
                                    amp = _bob_amplitude(
                                        False, wall_speed)
                                    x += -dy / dist * math.sin(phase) * amp
                                    y += dx / dist * math.sin(phase) * amp
                            self._prev_disp[spid] = (float(xy[0]),
                                                      float(xy[1]))
                            item.setPos(x, y)
                    self._puck_mode = snap.get("puck_mode", "carrier")
                    poss = snap.get("possession_player")
                    self._carrier_pid = (str(poss)
                                         if poss is not None else None)
                    # Beta15 lane B: ring owner is the puck's actual
                    # carrier only; possession-in-transit/faceoff/
                    # loose clears it (41% stale ring frames before).
                    self._ring_pid = _authoritative_ring_pid(snap)
                    px, py = snap.get("puck") or (100.0, 42.5)
                    self._puck_target = (float(px), float(py))
                    if self._puck_item is not None:
                        self._puck_item.setPos(*self._puck_target)
                    if self._fx_on:
                        self._fx_trail(self._puck_target,
                                       mode=self._puck_mode)
                    if self._follow_puck or self._follow_player_pid:
                        self._apply_camera()
            elif self._targets:
                # Raw-skate fallback (physics unavailable): ease.
                k = 0.35
                for pid, (tx, ty) in list(self._targets.items()):
                    item = self._dots.get(pid)
                    if item is None:
                        continue
                    pos = item.pos()
                    dx, dy = tx - pos.x(), ty - pos.y()
                    if dx * dx + dy * dy > 3600:
                        item.setPos(tx, ty)
                    else:
                        item.setPos(pos.x() + dx * k, pos.y() + dy * k)
                if self._puck_item is not None and self._puck_target:
                    pos = self._puck_item.pos()
                    tx, ty = self._puck_target
                    dx, dy = tx - pos.x(), ty - pos.y()
                    if dx * dx + dy * dy > 2500:
                        self._puck_item.setPos(tx, ty)
                    else:
                        self._puck_item.setPos(pos.x() + dx * 0.5,
                                               pos.y() + dy * 0.5)
            if not self._follow_puck and not self._follow_player_pid:
                self._apply_camera()
            self._readability_pass()
            # Carrier ring follows its token, gentle pulse so
            # possession reads at speed.  Beta15: _ring_pid is the
            # single authority (actual puck carrier); no owner = the
            # ring hides this tick, never lingers at a stale spot.
            if self._carrier_ring is not None:
                tok = self._dots.get(self._ring_pid or "")
                if tok is not None:
                    self._carrier_ring.setPos(tok.pos())
                    pulse = 1.0 + 0.10 * math.sin(now * 6.0)
                    self._carrier_ring.setScale(pulse)
                    self._carrier_ring.show()
                else:
                    self._carrier_ring.hide()
            self._expire_bursts(now)
            if self._fx_on:
                self._sync_trail(now)  # age-fade/expire even at rest
        except Exception:
            pass

    def _readability_pass(self):
        """Display-only token separation/clamp + puck attachment.

        Lane I (defects 3/4): engine positions can stack tokens at the
        boards (numbers merge) and park the goalie half in the net.
        Push overlapping tokens apart to touching distance, clamp
        every token fully onto the ice, and keep the puck attached to
        the carrier's stick. Carrier and goalies never move (others
        yield), so possession/goalie truth is not distorted. Positions
        are re-set from the engine frame every tick, so this cannot
        drift or accumulate.
        """
        items = list(self._dots.items())
        if not items:
            return
        pos = {pid: [it.pos().x(), it.pos().y()] for pid, it in items}
        goalies = {pid for pid, it in items
                   if getattr(it, "_goalie", False)}
        fixed = {pid for pid, _it in items
                 if pid == self._carrier_pid} | goalies
        for _ in range(4):
            for i in range(len(items)):
                pi, iti = items[i]
                for j in range(i + 1, len(items)):
                    pj, itj = items[j]
                    ax, ay = pos[pi]
                    bx, by = pos[pj]
                    # Beta15 lane B: wider wanted gap in a corner so
                    # the display pile spreads along the boards.
                    # Polish lane 4: wanted distance from the pair's
                    # actual radii (goalie+skater 5.9) -- the old flat
                    # 4.9 overlapped the bigger goalie disc by design.
                    mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
                    corner = ((mx < 34.0 or mx > RINK_L - 34.0)
                              and (my < 30.0 or my > RINK_W - 30.0))
                    want_d = _separation_distance(
                        getattr(iti, "_radius", 2.45),
                        getattr(itj, "_radius", 2.45), corner=corner)
                    dx, dy = bx - ax, by - ay
                    d2 = dx * dx + dy * dy
                    if d2 >= want_d * want_d:
                        continue
                    d = math.sqrt(d2)
                    if d < 0.01:
                        dx, dy, d = 1.0, 0.0, 1.0
                    push = (want_d - d) / d
                    # Carrier yields to a goalie (footage: carrier token
                    # parked over the goalie at the net, number hidden);
                    # otherwise fixed tokens never move.
                    if pi in goalies and pj not in goalies:
                        wi, wj = 0.0, 1.0
                    elif pj in goalies and pi not in goalies:
                        wi, wj = 1.0, 0.0
                    else:
                        wi = 0.0 if pi in fixed else (
                            1.0 if pj in fixed else 0.5)
                        wj = 0.0 if pj in fixed else (
                            1.0 if pi in fixed else 0.5)
                    pos[pi][0] -= dx * push * wi
                    pos[pi][1] -= dy * push * wi
                    pos[pj][0] += dx * push * wj
                    pos[pj][1] += dy * push * wj
            # Clamp inside the loop: clamping only at the end
            # re-compresses tokens stacked at the boards.
            for pid, it in items:
                r = getattr(it, "_radius", 2.45) + 0.4
                pos[pid][0] = min(max(pos[pid][0], r), RINK_L - r)
                pos[pid][1] = min(max(pos[pid][1], r), RINK_W - r)
                if pid in goalies:
                    pos[pid][0], pos[pid][1] = \
                        _clamp_goalie_out_of_net(pos[pid][0],
                                                 pos[pid][1])
                # Beta15: rectangular clamp let corner tokens sit in
                # the square outside the 28ft corner arc (off the
                # ice, stacked in the corner).  Project onto the arc.
                cx = 28.0 if pos[pid][0] < 28.0 else \
                    (RINK_L - 28.0 if pos[pid][0] > RINK_L - 28.0
                     else None)
                cy = 28.0 if pos[pid][1] < 28.0 else \
                    (RINK_W - 28.0 if pos[pid][1] > RINK_W - 28.0
                     else None)
                if cx is not None and cy is not None:
                    vx, vy = pos[pid][0] - cx, pos[pid][1] - cy
                    vd = math.hypot(vx, vy)
                    lim = 28.0 - r
                    if vd > lim and vd > 0.01:
                        pos[pid][0] = cx + vx / vd * lim
                        pos[pid][1] = cy + vy / vd * lim
        for pid, it in items:
            it.setPos(pos[pid][0], pos[pid][1])
        # Puck attached to carrier: never a detached dot while
        # possession is known.
        # Beta14: NEVER snap puck to carrier (teleport Caleb saw).
        # Engine puck is continuous; display attach only nudges
        # toward stick ring at capped glide, only in carrier mode.
        if self._puck_item is not None and self._carrier_pid and \
                getattr(self, "_puck_mode", "carrier") == "carrier":
            tok = self._dots.get(self._carrier_pid)
            if tok is not None:
                cx, cy = tok.pos().x(), tok.pos().y()
                px, py = (self._puck_item.pos().x(),
                          self._puck_item.pos().y())
                dx, dy = px - cx, py - cy
                d = math.hypot(dx, dy)
                if d > 3.4:
                    if d < 0.01:
                        dx, dy, d = 1.0, 0.0, 1.0
                    tx, ty = cx + dx / d * 3.1, cy + dy / d * 3.1
                    step = 0.9  # ft per render tick max glide
                    mx, my = tx - px, ty - py
                    md = math.hypot(mx, my)
                    if md > step:
                        mx, my = mx / md * step, my / md * step
                    self._puck_item.setPos(px + mx, py + my)

    def _render_skate(self, snap):
        try:
            with _watch_lock:
                meta = _watch["id_meta"]
            positions = snap.get("positions") or {}
            home_ids = {str(i) for i in (snap.get("on_ice_home") or [])}
            away_ids = {str(i) for i in (snap.get("on_ice_away") or [])}
            seen = set()
            self._puck_mode = snap.get("puck_mode", "carrier")
            poss = snap.get("possession_player")
            self._carrier_pid = str(poss) if poss is not None else None
            self._ring_pid = _authoritative_ring_pid(snap)
            home_fill, away_ring = self._team_token_colors()
            with _watch_lock:
                ha = _watch["home_abbr"] or "HOM"
                aa = _watch["away_abbr"] or "AWY"
            # Membership fallback: some snapshots carry positions but
            # no on-ice lists; id_meta team splits them exactly.
            _need_home, _need_away = not home_ids, not away_ids
            if _need_home or _need_away:
                for _pid in positions:
                    _m = meta.get(str(_pid), {})
                    if _m.get("team") == 0 and _need_home:
                        home_ids.add(str(_pid))
                    elif _m.get("team") == 1 and _need_away:
                        away_ids.add(str(_pid))
            # Strength pill for scorebug (skaters = on-ice minus
            # goalie).  Polish lane 4: EN was dead twice over -- the
            # spatial snapshot never emits goalie_pulled_* (and feed()
            # drops them), and the old PP-first elif hid it at 6v5
            # anyway.  Derive net-empty in the render layer from
            # membership + id_meta (no sim edit); explicit flags from
            # the non-spatial path still count.  EN beats PP.
            def _skaters(ids):
                return max(0, len(ids) - sum(
                    1 for i in ids if meta.get(i, {}).get("goalie")))
            hs, aws = _skaters(home_ids), _skaters(away_ids)
            en_home, en_away = _derive_net_empty(
                positions, home_ids, away_ids, meta)
            en_home = en_home or bool(snap.get("goalie_pulled_home"))
            en_away = en_away or bool(snap.get("goalie_pulled_away"))
            self._net_empty = (en_home, en_away)
            self._strength = _strength_pill_text(
                hs, aws, ha, aa, en_home=en_home, en_away=en_away) \
                if (home_ids and away_ids) else ""
            for pid, xy in positions.items():
                try:
                    x, y = float(xy[0]), float(xy[1])
                except Exception:
                    continue
                pids = str(pid)
                seen.add(pids)
                self._targets[pids] = (x, y)
                m = meta.get(pids, {})
                team = m.get("team")
                if team is None:
                    team = 0 if pids in home_ids else 1
                goalie = bool(m.get("goalie"))
                if pids not in self._dots:
                    # Lane I: skater slightly smaller (less merging at
                    # boards), goalie clearly bigger.  Polish lane 4:
                    # goalie z=3 (above skaters in a crease pile,
                    # below carrier ring 4 / puck 5) + inner team ring
                    # and a G badge shown in EVERY label mode (the old
                    # black pen erased the away team ring and names/off
                    # modes had no goalie marker at all).
                    r = _token_radius(goalie)
                    item = QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
                    item.setPos(x, y)
                    item.setZValue(3 if goalie else 2)
                    name = m.get("name", "")
                    # jersey number on token (EHM identity at a glance)
                    num = str(m.get("jersey") or "")
                    item._jersey = num
                    item._surname = (name.split()[-1] if name else "")
                    item._full_name = name
                    item._team_side = team
                    item._goalie = goalie
                    item._radius = r
                    lbl = QGraphicsTextItem(num, item)
                    lbl.setDefaultTextColor(
                        QColor(TOKENS["text_strong"]) if team == 0
                        else QColor(TOKENS["surface_alt"]))
                    f = lbl.font(); f.setPointSizeF(3.4); f.setBold(True)
                    lbl.setFont(f)
                    br = lbl.boundingRect()
                    lbl.setPos(-br.width() / 2, -br.height() / 2)
                    item._label = lbl  # keep Python ref or GC eats it
                    # Goalie inner ring (double-ring in team/contrast
                    # colour) + G badge at the token edge.
                    ir = r - 0.85
                    ring = QGraphicsEllipseItem(-ir, -ir, 2 * ir, 2 * ir,
                                                item)
                    ring.setBrush(QBrush(Qt.NoBrush))
                    ring.setZValue(1)
                    item._goalie_ring = ring
                    badge = QGraphicsEllipseItem(-1.25, -1.25, 2.5, 2.5,
                                                 item)
                    badge.setBrush(QBrush(QColor(TOKENS["gold"])))
                    badge.setPen(QPen(QColor("#10131c"), 0.35))
                    badge.setPos(r * 0.72, -r * 0.72)
                    badge.setZValue(2)
                    gtxt = QGraphicsTextItem("G", badge)
                    gtxt.setDefaultTextColor(QColor("#10131c"))
                    gf = gtxt.font(); gf.setPointSizeF(2.3)
                    gf.setBold(True); gtxt.setFont(gf)
                    gbr = gtxt.boundingRect()
                    gtxt.setPos(-gbr.width() / 2, -gbr.height() / 2)
                    item._goalie_badge = badge
                    item._goalie_badge_text = gtxt
                    ring.setVisible(goalie)
                    badge.setVisible(goalie)
                    self._scene.addItem(item)
                    self._dots[pids] = item
                item = self._dots[pids]
                # Token may predate meta (empty first snapshot): refresh
                # identity when meta arrives/changes, not just style.
                _name = m.get("name", "") or ""
                _num = str(m.get("jersey") or "")
                if (_name and _name != getattr(item, "_full_name", "")) \
                        or (_num and _num != getattr(item, "_jersey", "")):
                    item._full_name = _name or getattr(
                        item, "_full_name", "")
                    item._surname = (item._full_name.split()[-1]
                                     if item._full_name else "")
                    if _num:
                        item._jersey = _num
                    item._label_key = None
                item._team_side = team
                if getattr(item, "_label", None) is None:
                    lbl = QGraphicsTextItem(item._jersey, item)
                    f = lbl.font(); f.setPointSizeF(3.4); f.setBold(True)
                    lbl.setFont(f)
                    item._label = lbl
                    item._label_key = None
                # Tooltip: name + team, goalies flagged (was name only).
                _tip = getattr(item, "_full_name", "") or _name
                if _tip:
                    _tip = f"{_tip} · {ha if team == 0 else aa}" + \
                        (" · G" if goalie else "")
                    if item.toolTip() != _tip:
                        item.setToolTip(_tip)
                # Beta9 perf: brush/pen/label were rebuilt for every
                # token on every pump. They only depend on
                # (team, goalie, token colours, label mode/text).
                style_key = (team, goalie, home_fill.name(),
                             away_ring.name())
                item._goalie = goalie
                if getattr(item, "_style_key", None) != style_key:
                    item._style_key = style_key
                    # Polish lane 4: resize + re-z on a goalie flip --
                    # radius was creation-only, so a token created
                    # before meta arrived stayed skater-sized forever
                    # (and the readability clamp used the wrong r).
                    r = _token_radius(goalie)
                    item.setRect(-r, -r, 2 * r, 2 * r)
                    item._radius = r
                    item.setZValue(3 if goalie else 2)
                    if team == 0:
                        item.setBrush(QBrush(home_fill))
                        # Dark outline: token edge reads on white ice
                        # even when the team colour is pale.  Goalie
                        # keeps the team fill, thicker dark edge.
                        item.setPen(QPen(QColor("#10131c"),
                                         1.5 if goalie else 0.85))
                        item._num_color = _readable_on(home_fill)
                        _ring_col = _readable_on(home_fill)
                    else:
                        item.setBrush(QBrush(QColor("#ffffff")))
                        # Away goalie KEEPS the team-colour ring (the
                        # old black overwrite erased team identity).
                        item.setPen(QPen(away_ring, 1.5))
                        item._num_color = QColor("#10131c")
                        _ring_col = away_ring
                    _ring = getattr(item, "_goalie_ring", None)
                    if _ring is not None:
                        ir = r - 0.85
                        _ring.setRect(-ir, -ir, 2 * ir, 2 * ir)
                        _ring.setPen(QPen(_ring_col, 0.55))
                        _ring.setVisible(goalie)
                    _badge = getattr(item, "_goalie_badge", None)
                    if _badge is not None:
                        _badge.setPos(r * 0.72, -r * 0.72)
                        _badge.setVisible(goalie)
                    item._label_key = None  # force label recolour
                self._apply_label(item)
            for pids in [k for k in self._dots if k not in seen]:
                try:
                    self._scene.removeItem(self._dots.pop(pids))
                    self._targets.pop(pids, None)
                except Exception:
                    pass
            # carrier ring (pulsing gold ring, Dec23 visual parity)
            if self._carrier_ring is None and hasattr(self, "_scene"):
                ring = QGraphicsEllipseItem(-4.3, -4.3, 8.6, 8.6)
                ring.setBrush(QBrush(Qt.NoBrush))
                ring.setPen(QPen(QColor(TOKENS["gold"]), 1.25))
                ring.setZValue(4)
                ring.hide()  # interp tick shows it on the carrier;
                # unhidden it sat at scene origin (0,0) first frame
                self._scene.addItem(ring)
                self._carrier_ring = ring
            # Puck: bigger, white outline so it reads on any ice tint
            px, py = snap.get("puck") or (100.0, 42.5)
            self._puck_target = (float(px), float(py))
            if self._puck_item is None:
                self._puck_item = QGraphicsEllipseItem(-1.5, -1.5, 3.0, 3.0)
                self._puck_item.setBrush(QBrush(QColor(TOKENS["black"])))
                self._puck_item.setPen(QPen(QColor(TOKENS["gold"]), 0.9))
                self._puck_item.setZValue(5)
                self._puck_item.setPos(*self._puck_target)
                self._scene.addItem(self._puck_item)
            if self._fx_on:
                self._fx_trail(self._puck_target, mode=self._puck_mode)
        except Exception as e:
            print(f"[watch] render_skate failed: {e}")

    # -- beta closure: labels / banner / FX / screenshot / Auto -------
    def _effective_speed(self):
        # Multiplier on PRESENT_RATE. Auto (0): hurry quiet stretches;
        # big-moment slow-mo is applied separately in _interp_tick.
        if self._speed and self._speed > 0:
            return self._speed
        return 1.7

    def _apply_label(self, item):
        lbl = getattr(item, "_label", None)
        if lbl is None:
            return
        mode = getattr(self, "_label_mode", "numbers")
        goalie = bool(getattr(item, "_goalie", False))
        text = (getattr(item, "_surname", "") if mode == "names"
                else getattr(item, "_jersey", ""))
        key = (mode, text, getattr(item, "_team_side", 0), goalie)
        if getattr(item, "_label_key", None) == key:
            return
        item._label_key = key
        if mode == "off":
            # G badge is a separate child: goalies stay marked in
            # off/names modes (polish lane 4).
            lbl.hide(); return
        if not text:
            lbl.hide(); return
        lbl.setPlainText(text)
        lbl.setDefaultTextColor(getattr(
            item, "_num_color", QColor("#ffffff")))
        f = lbl.font()
        # Bigger goalie disc carries a bigger number.
        f.setPointSizeF(2.6 if mode == "names"
                        else 3.9 if goalie else 3.4)
        f.setBold(True); lbl.setFont(f)
        br = lbl.boundingRect()
        # Fit the label inside the token: two-digit numbers wider than
        # the disc merged with neighbours at the boards (defect 3).
        # Goalie disc (r=3.1) fits a wider number than a skater's.
        max_w = (8.5 if goalie else 7.5) if mode == "names" else \
            (4.7 if goalie else 3.7)
        scale = min(1.0, max_w / br.width()) if br.width() > 0 else 1.0
        lbl.setScale(scale)
        lbl.setPos(-br.width() * scale / 2, -br.height() * scale / 2)
        lbl.show()

    def _cycle_labels(self):
        modes = ("numbers", "names", "off")
        i = modes.index(self._label_mode)
        self._label_mode = modes[(i + 1) % len(modes)]
        self._btn_labels.setText(
            f"{self._label_mode.title()}")
        for item in self._dots.values():
            self._apply_label(item)

    def _update_banner(self):
        try:
            text = self._physics.banner() if self._physics else ""
        except Exception:
            text = ""
        if text and text != getattr(self, "_banner_sounded", ""):
            # Feel: a new GOAL/BIG SAVE banner sounds once (horn/crowd),
            # respecting Settings > Sound. Banner text is the trigger,
            # so replay/scrub re-showing the same banner stays quiet.
            self._banner_sounded = text
            try:
                from native_ui.sound_hooks import play
                if "GOAL" in text or "HAT TRICK" in text:
                    play("goal")
                elif "BIG SAVE" in text or "FIGHT" in text:
                    play("crowd")
                elif "PENALTY SHOT" in text:
                    play("whistle")
            except Exception:
                pass
        if not text:
            self._banner_sounded = ""
        if text:
            self._banner.setText(text)
            self._banner.adjustSize()
            self._banner.move(
                max(8, (self._view.width() - self._banner.width()) // 2),
                14)
            self._banner.show(); self._banner.raise_()
        else:
            self._banner.hide()

    def _toggle_fx(self, checked):
        self._fx_on = bool(checked)
        if not checked:
            self._clear_trail()
            for it, _born, _x, _y in self._burst_items:
                try: self._scene.removeItem(it)
                except Exception: pass
            self._burst_items = []

    def _clear_trail(self):
        """Beta15 lane B: stoppage/faceoff/reset -- no trail join."""
        if getattr(self, "_trail", None) is not None:
            self._trail.clear()
        for it in getattr(self, "_trail_items", []):
            try: self._scene.removeItem(it)
            except Exception: pass
        self._trail_items = []

    def _fx_trail(self, pt, mode=None):
        if self._trail is None:
            return
        now = time.monotonic()
        if self._trail.add(pt, now, mode=mode):
            self._sync_trail(now)

    def _sync_trail(self, now):
        """Reconcile line items with the TrailBuffer (fade + caps)."""
        if self._trail is None or not hasattr(self, "_scene"):
            return
        from PySide6.QtWidgets import QGraphicsLineItem
        segs = self._trail.segments(now)
        while len(self._trail_items) > len(segs):
            old = self._trail_items.pop(0)
            try: self._scene.removeItem(old)
            except Exception: pass
        while len(self._trail_items) < len(segs):
            line = QGraphicsLineItem()
            line.setZValue(1)
            self._scene.addItem(line)
            self._trail_items.append(line)
        for line, (x0, y0, x1, y1, alpha) in zip(self._trail_items,
                                                 segs):
            line.setLine(x0, y0, x1, y1)
            line.setPen(QPen(QColor(255, 215, 94, alpha), 0.7))

    def fx_burst(self, x, y):
        if not self._fx_on:
            return
        ring = QGraphicsEllipseItem(x-5, y-5, 10, 10)
        ring.setBrush(QBrush(Qt.NoBrush))
        ring.setPen(QPen(QColor(TOKENS["gold"]), 1.2)); ring.setZValue(6)
        self._scene.addItem(ring)
        # Beta15 lane B: burst rings expire/fade/expand (they used to
        # sit at the hit spot forever, up to 6 stale gold rings).
        self._burst_items.append((ring, time.monotonic(), x, y))
        while len(self._burst_items) > 4:
            old, _b, _x, _y = self._burst_items.pop(0)
            try: self._scene.removeItem(old)
            except Exception: pass

    def _expire_bursts(self, now):
        if not self._burst_items:
            return
        keep = []
        for ring, born, x, y in self._burst_items:
            age = now - born
            if age > 0.9:
                try: self._scene.removeItem(ring)
                except Exception: pass
                continue
            r = 5.0 + 7.0 * (age / 0.9)
            ring.setRect(x - r, y - r, 2 * r, 2 * r)
            col = QColor(TOKENS["gold"])
            col.setAlpha(int(220 * (1.0 - age / 0.9)))
            ring.setPen(QPen(col, 1.2))
            keep.append((ring, born, x, y))
        self._burst_items = keep

    def _save_screenshot(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, "Save rink screenshot", "puck-dynasty-rink.png",
            "PNG image (*.png)")
        if path:
            ok = self._view.grab().save(path)
            self._status.setText(
                f"Screenshot saved: {path}" if ok
                else "Screenshot failed to save.")

    # -- shot chart ---------------------------------------------------

    def _render_chart(self):
        try:
            with _watch_lock:
                home_name = _watch["home_name"]
                habbr = _watch["home_abbr"] or "HOME"
                aabbr = _watch["away_abbr"] or "AWAY"
            # Clear old markers.
            for item, _ in self._chart_markers:
                try:
                    self._chart_scene.removeItem(item)
                except Exception:
                    pass
            self._chart_markers = []
            last_by_shooter = {}
            n_shots = n_goals = 0
            # Lane I: presented shots only -- _watch["events"] is the
            # sim thread's future (full-game chart during P1).
            for ev in list(getattr(self, "_released_events", [])):
                if not isinstance(ev, dict):
                    continue
                et = ev.get("type")
                if et in ("shot", "missed_shot", "blocked_shot"):
                    pos = ev.get("shooter_pos")
                    if not pos or len(pos) < 2:
                        continue
                    att = str(ev.get("attacking_team") or "")
                    ti = 0 if att and att == home_name else 1
                    self._chart_markers.append(
                        (None, {"x": float(pos[0]), "y": float(pos[1]),
                                "team": ti, "ev": ev, "goal": False}))
                    sh = ev.get("shooter")
                    key = getattr(sh, "id", None) or _player_name(sh)
                    last_by_shooter[key] = len(self._chart_markers) - 1
                    n_shots += 1
                elif et == "goal":
                    n_goals += 1
                    sh = ev.get("shooter")
                    key = getattr(sh, "id", None) or _player_name(sh)
                    idx = last_by_shooter.get(key)
                    if idx is not None:
                        item, mk = self._chart_markers[idx]
                        mk["goal"] = True
                        mk["goal_ev"] = ev
            # Draw markers.
            drawn = []
            for _, mk in self._chart_markers:
                col = QColor(TOKENS["accent"]) if mk["team"] == 0 else QColor(
                    TOKENS["danger"])
                if mk["goal"]:
                    it = QGraphicsEllipseItem(-3.4, -3.4, 6.8, 6.8)
                    it.setBrush(QBrush(col))
                    it.setPen(QPen(QColor(TOKENS["gold"]), 2.0))
                    it.setOpacity(0.9)
                else:
                    it = QGraphicsEllipseItem(-2.0, -2.0, 4.0, 4.0)
                    it.setBrush(QBrush(col))
                    it.setPen(QPen(Qt.NoPen))
                    it.setOpacity(0.8)
                it.setPos(mk["x"], mk["y"])
                it.setZValue(3)
                it.setData(0, len(drawn))
                self._chart_scene.addItem(it)
                drawn.append((it, mk))
            self._chart_markers = drawn
            self._chart_legend.setText(
                f'<span style="color:{TOKENS["accent"]}">●</span> {habbr} shots<br>'
                f'<span style="color:{TOKENS["danger"]}">●</span> {aabbr} shots<br>'
                f'<span style="color:{TOKENS["gold"]}">◉</span> Goal<br>'
                f"{n_shots} shot attempts · {n_goals} goals")
        except Exception as e:
            print(f"[watch] render_chart failed: {e}")

    def _chart_click(self, event):
        try:
            pos = event.scenePos()
            best, bd = None, 8.0
            for item, mk in self._chart_markers:
                d = ((item.pos().x() - pos.x()) ** 2 +
                     (item.pos().y() - pos.y()) ** 2) ** 0.5
                if d < bd:
                    bd, best = d, mk
            if best is None:
                self._chart_detail.setText(
                    "Click any shot marker for the play details.")
                return
            ev = best.get("goal_ev") or best["ev"]
            rows = [
                ("GOAL" if best["goal"] else "Shot attempt", ""),
                ("Shooter", _player_name(ev.get("shooter"))),
                ("Team", str(ev.get("attacking_team")
                             or ev.get("scoring_team") or "")),
                ("When", f"{_period_label(ev.get('period', 1))} "
                         f"{_fmt_clock(ev.get('clock', 0))}"),
            ]
            if ev.get("shot_type"):
                rows.append(("Shot",
                             str(ev["shot_type"]).replace("_", " ")))
            if ev.get("location"):
                rows.append(("From",
                             str(ev["location"]).replace("_", " ")))
            if ev.get("distance") is not None:
                try:
                    rows.append(("Distance",
                                 f"{round(float(ev['distance']))} ft"))
                except Exception:
                    pass
            self._chart_detail.setText("<br>".join(
                f"<b>{k}:</b> {v}" if v else f"<b>{k}</b>"
                for k, v in rows))
        except Exception as e:
            print(f"[watch] chart click failed: {e}")

    # -- live box score ------------------------------------------------

    def _clear_box(self):
        self._box_head = None
        self._box_head_text = ""
        clear_layout(self._box_layout)

    def _box_head_str(self, a_abbr, h_abbr):
        return (f"<b>{a_abbr} {self._score['away']} — "
                f"{self._score['home']} {h_abbr}</b> &nbsp;·&nbsp; "
                f"{'Final' if self._finished else _period_label(self._period) + ' ' + _fmt_clock(self._clock)}")

    def _update_box_head(self):
        """Sync live Box Score header clock/score with scorebug."""
        head = getattr(self, "_box_head", None)
        if head is None:
            return
        try:
            with _watch_lock:
                a_abbr = _watch["away_abbr"] or "AWY"
                h_abbr = _watch["home_abbr"] or "HOM"
            text = self._box_head_str(a_abbr, h_abbr)
            if text != getattr(self, "_box_head_text", ""):
                self._box_head_text = text
                head.setText(text)
        except RuntimeError:
            self._box_head = None  # C++ label already deleted
        except Exception as e:
            print(f"[watch] box head sync failed: {e}")

    def _render_box(self, force=False):
        try:
            with _watch_lock:
                sim = _watch["sim"]
                meta = dict(_watch["id_meta"])
                home_name = _watch["home_name"]
                a_abbr = _watch["away_abbr"] or "AWY"
                h_abbr = _watch["home_abbr"] or "HOM"
            # Lane I: presented events only. _watch["events"] and
            # sim.game_stats are the sim thread's future -- the box
            # showed final goals/stats during P1. Full game_stats are
            # used only once presentation reaches Final.
            events = list(getattr(self, "_released_events", []))
            self._clear_box()
            if sim is None and not events:
                self._box_layout.addWidget(self._empty(
                    "No live game — start one from the Visual tab."))
                return
            head = QLabel(self._box_head_str(a_abbr, h_abbr))
            head.setObjectName("section-header")
            head.setWordWrap(True)
            self._box_head = head
            self._box_head_text = head.text()
            self._box_layout.addWidget(head)
            gs = {}
            if self._finished and sim is not None:
                gs = _normalize_gs(safe_call(
                    lambda: getattr(sim, "game_stats", None), {},
                    context="watch/box:game_stats") or {})
            # Scoring summary
            sh = QLabel("Scoring Summary")
            sh.setObjectName("section-header")
            self._box_layout.addWidget(sh)
            goals = [e for e in events
                     if isinstance(e, dict) and e.get("type") == "goal"]
            if goals:
                for ev in goals:
                    a = ev.get("assists") or []
                    al = (f" ({', '.join(_player_name(x) for x in a)})"
                          if a else " (unassisted)")
                    lbl = QLabel(
                        f"🚨 {_period_label(ev.get('period', 1))} "
                        f"{_fmt_clock(ev.get('clock', 0))} — "
                        f"<b>{_player_name(ev.get('shooter'))}</b>{al} · "
                        f"{a_abbr} {ev.get('away_score', 0)}–"
                        f"{ev.get('home_score', 0)} {h_abbr}")
                    style_text(lbl, None, 13, None, extra="padding: 2px 0;")
                    self._box_layout.addWidget(lbl)
            else:
                self._box_layout.addWidget(QLabel("No goals yet."))
            # Skaters
            skaters, goalies = [], []
            if not gs:
                # Live: derive from presented events (G/A/SOG/Hits/Blk;
                # FO from faceoff winners; goalie SA/SV from shots).
                rows = {}
                def _row(player):
                    if player is None:
                        return None
                    key = getattr(player, "id", None) or _player_name(player)
                    if key not in rows:
                        rows[key] = {"name": _player_name(player),
                                     "player": player,
                                     "pos": _pos_short(player),
                                     "g": 0, "a": 0, "sog": 0, "hits": 0,
                                     "blk": 0, "fo_w": 0, "fo_l": 0}
                    return rows[key]
                gstats = {}
                for ev in events:
                    et = ev.get("type")
                    if et == "goal":
                        # SOG definition (watch_ledger): save+goal.
                        # A "shot" event is only an attempt release;
                        # counting it made skater SOG exceed team
                        # shots (beta22 defect 2).
                        r = _row(ev.get("shooter"))
                        if r:
                            r["g"] += 1; r["sog"] += 1
                        for a_ in (ev.get("assists") or []):
                            ra = _row(a_)
                            if ra:
                                ra["a"] += 1
                        if not ev.get("empty_net"):
                            # Goal events carry no goaltender; charge
                            # the defending side's seen goalie (most
                            # SA), else a placeholder so SA still
                            # reconciles with opposing SOG.
                            scoring = _side_of(
                                ev.get("scoring_team")
                                or ev.get("team"),
                                home_name, self._away_name)
                            defending = ("away" if scoring == "home"
                                         else "home")
                            cand = [g for g in gstats.values()
                                    if g.get("team") == defending]
                            if cand:
                                g = max(cand, key=lambda x: x["sa"])
                            else:
                                g = gstats.setdefault(
                                    "(goalie %s)" % defending,
                                    {"name": "(goalie)",
                                     "team": defending, "sa": 0,
                                     "saves": 0, "ga": 0})
                            g["sa"] += 1; g["ga"] += 1
                    elif et == "save":
                        r = _row(ev.get("player"))
                        if r:
                            r["sog"] += 1
                        gt = ev.get("goaltender") or ev.get("goalie")
                        defending = _side_of(ev.get("team"), home_name,
                                             _watch["away_name"])
                        if gt is not None:
                            g = gstats.setdefault(
                                _player_name(gt),
                                {"name": _player_name(gt),
                                 "team": defending, "sa": 0,
                                 "saves": 0, "ga": 0})
                            g["team"] = defending
                            g["sa"] += 1; g["saves"] += 1
                    elif et == "blocked_shot":
                        r = _row(ev.get("blocker"))
                        if r:
                            r["blk"] += 1
                    elif et == "hit":
                        r = _row(ev.get("hitting_player"))
                        if r:
                            r["hits"] += 1
                    elif et == "faceoff":
                        w = _row(ev.get("winner_player"))
                        if w:
                            w["fo_w"] += 1
                        for ckey in ("home_center", "away_center"):
                            c = ev.get(ckey)
                            if c is not None and c is not ev.get(
                                    "winner_player"):
                                rc = _row(c)
                                if rc:
                                    rc["fo_l"] += 1
                for r in rows.values():
                    r["p"] = r["g"] + r["a"]
                    r["fo"] = f"{r['fo_w']}-{r['fo_l']}"
                    skaters.append(r)
                for g in gstats.values():
                    sa, sv = g["sa"], g["saves"]
                    g["svp"] = round(sv / sa * 100, 1) if sa else None
                    goalies.append(g)
            for pid, st in gs.items():
                try:
                    m = meta.get(pid, {})
                    nm = m.get("name") or "?"
                    _line = _stat_line(st)
                    if m.get("goalie"):
                        sa, sv, ga = _line["sa"], _line["saves"], _line["ga"]
                        if sa <= sv:
                            sa = sv + ga
                        goalies.append({"name": nm, "sa": sa, "saves": sv,
                                        "ga": ga,
                                        "svp": (round(sv / sa * 100, 1)
                                                if sa else None)})
                    else:
                        # Canonical keys goals/assists/faceoff_wins
                        # via _stat_line; reading g/a/faceoffs_won
                        # showed every scorer at G=0 (beta22).
                        g, a_ = _line["g"], _line["a"]
                        skaters.append({
                            "name": nm,
                            "player": st.get("player"),
                            "pos": _pos_short(st.get("player")),
                            "g": g, "a": a_, "p": g + a_,
                            "sog": _line["sog"],
                            "hits": _line["hits"],
                            "blk": _line["blk"],
                            "fo": f"{_line['fo_w']}-{_line['fo_l']}",
                        })
                except Exception:
                    continue
            skaters.sort(key=lambda r: (r["p"], r["g"]), reverse=True)
            ph = QLabel("Skaters")
            ph.setObjectName("section-header")
            self._box_layout.addWidget(ph)
            tbl = QTableWidget(len(skaters), 9)
            tbl.setHorizontalHeaderLabels(
                ["Player", "Pos", "G", "A", "P", "SOG", "Hits", "Blk", "FO"])
            tbl.horizontalHeader().setSectionResizeMode(0,
                                                        QHeaderView.Stretch)
            tbl.verticalHeader().setVisible(False)
            tbl.setEditTriggers(QTableWidget.NoEditTriggers)
            for i, s in enumerate(skaters):
                for j, v in enumerate(
                        [s["name"], s["pos"], s["g"], s["a"], s["p"],
                         s["sog"], s["hits"], s["blk"], s["fo"]]):
                    item = QTableWidgetItem(str(v))
                    if j == 0 and s.get("player") is not None:
                        # Store the player object for click-through.
                        item.setData(Qt.UserRole, s["player"])
                    tbl.setItem(i, j, item)
                if s.get("player") is not None:
                    from .base import decorate_player_row, people_table_style
                    people_table_style(tbl)
                    decorate_player_row(tbl, i, s["player"], 0, 1, None)
            # Click a player name to open their profile (web parity).
            tbl.cellClicked.connect(
                lambda r, c, _t=tbl: self._box_player_click(_t, r, c))
            self._box_layout.addWidget(tbl)
            if goalies:
                gh = QLabel("Goaltenders")
                gh.setObjectName("section-header")
                self._box_layout.addWidget(gh)
                gl = QTableWidget(len(goalies), 5)
                gl.setHorizontalHeaderLabels(
                    ["Goaltender", "SA", "Saves", "SV%", "GA"])
                gl.horizontalHeader().setSectionResizeMode(
                    0, QHeaderView.Stretch)
                gl.verticalHeader().setVisible(False)
                gl.setEditTriggers(QTableWidget.NoEditTriggers)
                for i, gg in enumerate(goalies):
                    svp = "–" if gg["svp"] is None else f"{gg['svp']:.1f}%"
                    for j, v in enumerate(
                            [gg["name"], gg["sa"], gg["saves"], svp,
                             gg["ga"]]):
                        gl.setItem(i, j, QTableWidgetItem(str(v)))
                self._box_layout.addWidget(gl)
            # Full box score once the game is recorded.
            btn = QPushButton("Open Full Box Score")
            btn.setObjectName("primary-btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setEnabled(self._finished)
            btn.setToolTip("Available once the game ends and is recorded."
                           if not self._finished else "")
            btn.clicked.connect(self._open_full_boxscore)
            self._box_layout.addWidget(btn)
            self._box_layout.addStretch()
        except Exception as e:
            print(f"[watch] render_box failed: {e}")

    def _open_full_boxscore(self):
        try:
            with _watch_lock:
                d = _watch["date"]
                home, away = _watch["home"], _watch["away"]
            dlg = BoxscoreDialog(self.game)
            dlg.set_game(d, home, away)
            modal.exec_dialog(dlg)
        except Exception as e:
            print(f"[watch] open boxscore failed: {e}")

    def _box_player_click(self, table, row, col):
        """Open the player profile when a box-score name is clicked."""
        try:
            if col != 0:
                return
            item = table.item(row, 0)
            if item is None:
                return
            player = item.data(Qt.UserRole)
            if player is None:
                return
            fn = getattr(self.main_window, "show_player", None)
            if callable(fn):
                fn(player)
        except Exception as e:
            print(f"[watch] box player click failed: {e}")

    # -- D-11 InGamePopup ports (mainline pbp_visual_sim parity) --------

    def _show_player_card(self, pid):
        """Player card popup for a clicked dot (InGamePopup port)."""
        try:
            with _watch_lock:
                meta = dict(_watch["id_meta"])
                sim = _watch["sim"]
                home_name, away_name = _watch["home_name"], _watch["away_name"]
            m = meta.get(str(pid), {})
            name = m.get("name", "Player")
            is_home = m.get("team") == 0
            team = home_name if is_home else away_name
            player = None
            try:
                for team_obj in (getattr(sim, "home_team", None),
                                 getattr(sim, "away_team", None)):
                    for p in (getattr(team_obj, "roster", None) or []):
                        if str(getattr(p, "id", "")) == str(pid):
                            player = p
                            break
                    if player is not None:
                        break
            except Exception:
                pass
            pos = _pos_short(player)
            if not pos:
                pos = "G" if m.get("goalie") else "?"
            # Talent tier (mainline directive: numeric overall is never
            # shown to the user).
            try:
                from attribute_composites import talent_tier_for_player
                tier = (talent_tier_for_player(player)
                        if player is not None else "?")
            except Exception:
                tier = "?"
            # His night so far on the clock being shown: the sim is ahead.
            rows = []
            try:
                _line = self._ledger.player_line(pid)
                if m.get("goalie"):
                    sv, sa = _line["saves"], _line["sa"]
                    rows = [("Saves", str(sv)), ("Shots faced", str(sa)),
                            ("SV%", f"{(sv / sa * 100):.1f}%"
                             if sa else "–")]
                else:
                    g, a = _line["g"], _line["a"]
                    rows = [("Goals", str(g)), ("Assists", str(a)),
                            ("Points", str(g + a)),
                            ("Shots", str(_line["sog"])),
                            ("Hits", str(_line["hits"]))]
            except Exception:
                pass
            if self._card_dialog is not None:
                try:
                    self._card_dialog.close()
                except Exception:
                    pass
            dlg = QDialog(self)
            dlg.setWindowTitle("Player")
            dlg.setMinimumWidth(240)
            lay = QVBoxLayout(dlg)
            nm = QLabel(name)
            style_text(nm, None, 14, "bold")
            nm.setWordWrap(True)
            lay.addWidget(nm)
            sub = QLabel(f"{team} · {pos} · {tier}")
            style_text(sub, "good_light", None, "bold")
            lay.addWidget(sub)
            for k, v in rows:
                r = QLabel(f"<b>{k}:</b> {v}")
                lay.addWidget(r)
            close = QPushButton("Close")
            close.setCursor(Qt.PointingHandCursor)
            close.clicked.connect(dlg.close)
            lay.addWidget(close)
            self._card_dialog = dlg
            dlg.show()  # non-modal: the game keeps playing
        except Exception as e:
            print(f"[watch] player card failed: {e}")

    def _show_three_stars(self):
        """Three-stars popup at game end (mainline _show_stars port)."""
        try:
            with _watch_lock:
                sim = _watch["sim"]
                home, away = _watch["home"], _watch["away"]
            if sim is None:
                return
            # The league's own pick, the one the box score keeps.
            from stars import select_three_stars
            stars = [(s["score"], s["name"], s["team_name"], s["line"])
                     for s in select_three_stars({
                         "game_stats": sim.game_stats,
                         "home_score": sim.home_score,
                         "away_score": sim.away_score,
                         "winner": home if sim.home_score > sim.away_score
                         else away,
                         "notable_events": sim.notable_events}, home, away)]
            if not stars:
                return
            dlg = QDialog(self)
            dlg.setWindowTitle("Three Stars")
            dlg.setMinimumWidth(300)
            lay = QVBoxLayout(dlg)
            title = QLabel("Three stars")
            style_text(title, "good_light", 14, "bold")
            title.setAlignment(Qt.AlignCenter)
            lay.addWidget(title)
            medals = ("1st", "2nd", "3rd")
            for i, (_score, name, tname, line) in enumerate(stars[:3]):
                card = QFrame()
                card.setFrameShape(QFrame.StyledPanel)
                cl = QVBoxLayout(card)
                ml = QLabel(f"{medals[i]} STAR")
                style_text(ml, "gold", None, "bold")
                cl.addWidget(ml)
                nl = QLabel(name)
                style_text(nl, None, 13, "bold")
                cl.addWidget(nl)
                sl = QLabel(f"{tname} · {line}")
                style_text(sl, "muted")
                cl.addWidget(sl)
                lay.addWidget(card)
            close = QPushButton("Close")
            close.setCursor(Qt.PointingHandCursor)
            close.clicked.connect(dlg.close)
            lay.addWidget(close)
            prev = getattr(self, "_three_stars_dialog", None)
            if prev is not None:
                try:
                    prev.close()
                except Exception as e:
                    print(f"[watch] three-stars replace failed: {e}")
            self._three_stars_dialog = dlg
            dlg.show()  # non-modal; closed on hideEvent (see above)
        except Exception as e:
            print(f"[watch] three stars failed: {e}")

    @staticmethod
    def _empty(msg):
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignCenter)
        style_text(lbl, "faint", 14, None, extra="padding: 24px;")
        return lbl
