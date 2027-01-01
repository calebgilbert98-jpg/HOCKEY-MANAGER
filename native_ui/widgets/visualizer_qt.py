"""Qt adapter over the Dec 23-24 physics visualizer (presentation only).

rink_geometry + visualizer_engine are pure Python and were ported
verbatim from the fix tree: hard boards (corner arc), swept net CCD
(net is a fixed barrier except goal-mouth entry), formation slots,
deterministic frames. This adapter is the only Qt-side glue:

- feed(ev): same PBP event dicts GameSim emits (corner-origin sim
  coords in, engine converts internally).
- snapshot(): latest frame converted back to corner-origin sim
  coords in the exact shape WatchScreen._render_skate already draws
  (positions/on_ice_home/on_ice_away/possession_player/puck), so the
  existing token renderer, carrier ring, labels and camera keep
  working -- but positions now come from the physics engine
  (formations/boards/net) instead of raw skate teleports.
- banner(): GOAL / BIG SAVE / etc. from engine cues + last event.
- label modes: numbers -> names -> off (EHM legibility cycle).

Never raises into the GUI: any engine failure returns None and the
caller falls back to the raw skate snapshot (named, not silent --
`self.error` records why).
"""
import time


LABEL_MODES = ("numbers", "names", "off")

# Net geometry in sim coords (200x85 rink, goal lines x=11/189).
# The net sits BEHIND its goal line; beta22 drew it straddling the
# line (x=10..12) so a goalie parked on the line read half-clipped
# by the net. draw_rink (watch.py) and the token clamp below share
# these boxes so picture and clamp can never drift apart.
NET_BOXES = ((8.6, 39.5, 11.0, 45.5), (189.0, 39.5, 191.4, 45.5))
GOAL_LINES_X = (11.0, 189.0)
RINK_W_FT = 85.0


def clamp_goalie_out_of_net(x, y):
    """Display clamp: a goalie in the goal-mouth lane keeps his token
    centre on the crease side of the goal line (never parked inside
    the net). Behind-net puck play (|y-centre| > lane) is untouched,
    as are skaters -- wrap-arounds are real hockey."""
    cy = RINK_W_FT / 2.0
    if abs(y - cy) > 4.5:
        return x, y
    if x < 100.0:
        return max(x, GOAL_LINES_X[0] + 1.2), y
    return min(x, GOAL_LINES_X[1] - 1.2), y


# Banner actor per event kind. Beta21/22 footage: "BIG SAVE — <shooter>"
# because the generic key order tried player/shooter before goalie.
# The credited name must be the actor OF THE BANNER, per kind, using
# the field names the sim actually emits (watch._event_text parity).
_BANNER_ACTOR_KEYS = {
    "goal": ("scorer", "shooter", "player"),
    "hat_trick": ("scorer", "shooter", "player"),
    "save": ("goalie", "goaltender"),
    "big_save": ("goalie", "goaltender"),
    "hit": ("hitting_player", "player"),
    "fight": ("player",),
    "penalty_shot": ("player", "shooter"),
    "goalie_pulled": ("goalie", "goaltender", "team"),
}
_BANNER_GENERIC = ("hit", "goal", "save", "fight", "unknown", "penalty")


def banner_actor(ev):
    """Credited name for ev's banner, '' when the event names nobody
    creditable (a save with no goalie field shows plain BIG SAVE --
    never the shooter)."""
    if not isinstance(ev, dict):
        return ""
    kind = str(ev.get("type") or "")
    for key in _BANNER_ACTOR_KEYS.get(kind, ("player",)):
        v = ev.get(key)
        who = getattr(v, "full_name", None) or (
            v if isinstance(v, str) else "")
        who = str(who or "").strip()
        if who and who.lower() not in _BANNER_GENERIC:
            return who
    return ""


_BANNER_KINDS = {
    "goal": "🚨 GOAL",
    "big_save": "🧤 BIG SAVE",
    "save": "🧤 BIG SAVE",
    "hit": "💥 BIG HIT",
    "fight": "🥊 FIGHT",
    "penalty_shot": "⚡ PENALTY SHOT",
    "goalie_pulled": "🥅 GOALIE PULLED",
    "hat_trick": "🎩 HAT TRICK",
}



# --- Beta15 lane B: pure presentation helpers (Qt-free, unit-tested) ---
# Footage defects: banner thrash (BIG SAVE<->BIG HIT on every release),
# puck trail drawn across the rink on a faceoff reset + 48-segment
# full-alpha spaghetti, stale carrier ring (shown for the authoritative
# possession player while the puck was loose/in flight/at the dot:
# 41% of ring frames in qa_beta15_laneB), burst rings that never expired.
import math as _math
from collections import deque as _deque

STOPPAGE_TYPES = frozenset({
    "faceoff", "period_start", "period_end", "goalie_freeze", "icing",
    "offside", "fight", "brawl", "penalty_shot", "shootout_start",
    "shootout_attempt", "game_end", "game_start"})

_BANNER_PRIORITY = {"goal": 100, "hat_trick": 100, "penalty_shot": 90,
                    "fight": 80, "goalie_pulled": 60, "big_save": 40,
                    "save": 40, "hit": 30}
# Pass9 footage defect: BIG SAVE banner (2.0 wall-s hold) still up
# while puck/cluster had moved to the other zone and LATEST had
# moved on -- at ~4.7 game-s/wall-s, 2.0 wall-s is ~9 game-s of
# play. Routine banners (save/hit) now hold 1.2 wall-s; GOAL keeps
# 3.5 (stoppage, puck dead, celebration is the point).
_BANNER_HOLD = {"goal": 3.5, "hat_trick": 3.5,
                "save": 1.2, "big_save": 1.2, "hit": 1.2}  # wall-s
_BANNER_MIN_HOLD = 1.2        # wall-s a banner cannot be displaced by
                              # an equal/lower-priority banner
_BANNER_QUEUE_TTL = 1.4       # queued banner older than this is stale
                              # (pass9: was 2.5 wall-s ~ 12 game-s)
_BANNER_KIND_COOLDOWN = 3.5   # routine kind (hit/save) re-arm floor


class BannerQueue:
    """One banner at a time: min-hold + priority queue + kind cooldown.

    Higher priority preempts only when it outranks the current banner
    by >=30 (GOAL/FIGHT over BIG SAVE; BIG SAVE over BIG HIT waits for
    min-hold).  A lower-priority banner arriving during a higher one
    is dropped, not queued -- a BIG HIT shown 2s after the save is
    stale news.  Equal/higher arrivals inside min-hold queue (single
    slot, highest priority wins) and expire after _BANNER_QUEUE_TTL.
    Routine kinds also cool down: a save/hit banner cannot re-arm
    within _BANNER_KIND_COOLDOWN of the last one shown, so a dense
    sequence shows one BIG SAVE, not a strobe of them.
    """

    def __init__(self):
        self._cur = None      # [kind, text, shown_at, expires_at]
        self._pending = None  # [kind, text, queued_at]
        self._last_shown = {}  # kind -> wall time
        self._seen_keys = _deque(maxlen=64)

    def _show(self, kind, text, now):
        hold = _BANNER_HOLD.get(kind, 2.0)
        self._cur = [kind, text, now, now + hold]
        self._last_shown[kind] = now
        return True

    def push(self, kind, text, now, key=None):
        if not text or kind not in _BANNER_PRIORITY:
            return False
        if key is not None:
            if key in self._seen_keys:
                return False
            self._seen_keys.append(key)
        self.current(now)  # expire/promote before deciding
        if self._cur is not None and self._cur[1] == text:
            return False
        pri = _BANNER_PRIORITY[kind]
        if pri < 60:
            last = self._last_shown.get(kind)
            if last is not None and now - last < _BANNER_KIND_COOLDOWN:
                return False
        if self._cur is None:
            return self._show(kind, text, now)
        cur_pri = _BANNER_PRIORITY[self._cur[0]]
        if pri - cur_pri >= 30:
            self._pending = None
            return self._show(kind, text, now)
        if pri < cur_pri:
            return False        # stale-by-the-time-it-shows: drop
        if now - self._cur[2] >= _BANNER_MIN_HOLD and pri >= cur_pri:
            return self._show(kind, text, now)
        if self._pending is None or \
                pri >= _BANNER_PRIORITY[self._pending[0]]:
            self._pending = [kind, text, now]
        return False

    def current(self, now):
        if self._cur is not None and now >= self._cur[3]:
            self._cur = None
        if self._cur is None and self._pending is not None:
            kind, text, queued_at = self._pending
            self._pending = None
            if now - queued_at <= _BANNER_QUEUE_TTL:
                self._show(kind, text, now)
        # Promote a queued banner once min-hold has elapsed even if
        # the current banner's full hold has not (queue is the point).
        if self._cur is not None and self._pending is not None and \
                now - self._cur[2] >= _BANNER_MIN_HOLD:
            kind, text, queued_at = self._pending
            self._pending = None
            if now - queued_at <= _BANNER_QUEUE_TTL:
                self._show(kind, text, now)
        return self._cur[1] if self._cur else ""


class TrailBuffer:
    """Puck trail segments with fade, caps and discontinuity clearing.

    Beta14 drew up to 48 full-alpha segments and joined the pre- and
    post-faceoff puck spots with one line across the rink.  Here:
    at most MAX_SEGMENTS segments / MAX_TOTAL_FT of arc / MAX_AGE_S
    old, alpha fades with age, a jump over JUMP_CLEAR_FT (stoppage
    reset, starved render tick) clears instead of drawing the join,
    and dead/faceoff puck modes clear outright.
    """

    MAX_SEGMENTS = 18
    MAX_TOTAL_FT = 55.0
    MAX_AGE_S = 1.1
    MIN_SEG_FT = 1.5
    JUMP_CLEAR_FT = 14.0
    CLEAR_MODES = frozenset({"dead", "faceoff"})

    def __init__(self):
        self._segs = _deque()  # (x0, y0, x1, y1, born_wall)
        self._anchor = None

    def clear(self):
        self._segs.clear()
        self._anchor = None

    def __len__(self):
        return len(self._segs)

    def add(self, pt, now, mode=None):
        """Feed a puck point; returns True if the segment set changed
        in a way the renderer must resync (cleared or new segment)."""
        if mode in self.CLEAR_MODES:
            had = bool(self._segs) or self._anchor is not None
            self.clear()
            return had
        x, y = float(pt[0]), float(pt[1])
        if self._anchor is None:
            self._anchor = (x, y)
            return False
        ax, ay = self._anchor
        dist = _math.hypot(x - ax, y - ay)
        if dist > self.JUMP_CLEAR_FT:
            self.clear()
            self._anchor = (x, y)
            return True
        if dist < self.MIN_SEG_FT:
            return False
        self._segs.append((ax, ay, x, y, now))
        self._anchor = (x, y)
        self._trim(now)
        return True

    def _trim(self, now):
        while self._segs and now - self._segs[0][4] > self.MAX_AGE_S:
            self._segs.popleft()
        while len(self._segs) > self.MAX_SEGMENTS:
            self._segs.popleft()
        total = sum(_math.hypot(s[2]-s[0], s[3]-s[1]) for s in self._segs)
        while self._segs and total > self.MAX_TOTAL_FT:
            s = self._segs.popleft()
            total -= _math.hypot(s[2]-s[0], s[3]-s[1])

    def segments(self, now):
        """[(x0,y0,x1,y1,alpha)] oldest first, alpha 30..150 by age."""
        self._trim(now)
        out = []
        for x0, y0, x1, y1, born in self._segs:
            age = max(0.0, now - born)
            alpha = int(150 - 120 * min(1.0, age / self.MAX_AGE_S))
            out.append((x0, y0, x1, y1, alpha))
        return out


def authoritative_ring_pid(snapshot):
    """The ONE carrier-ring authority: the player the puck is actually
    on (puck_mode == 'carrier' and puck_carrier set and on the ice).
    Possession-in-transit, faceoff winner, loose/flight/dead puck all
    return None so the ring clears instead of going stale."""
    if not snapshot or snapshot.get("puck_mode") != "carrier":
        return None
    pid = snapshot.get("puck_carrier")
    if pid is None:
        return None
    positions = snapshot.get("positions") or {}
    # The key that really matched: callers look it up in positions.
    return next((k for k in (str(pid), pid) if k in positions), None)


# --- Polish lane 4: goalie-token / empty-net presentation helpers ---
# Display-only and Qt-free (unit-tested).  The spatial snapshot never
# carries goalie_pulled_* flags and feed() drops them, so net-empty is
# DERIVED here from on-ice membership + id_meta -- no sim/snapshot
# contract change, zero sim outcome change.
GOALIE_TOKEN_R = 3.1
SKATER_TOKEN_R = 2.45


def token_radius(goalie):
    """Token disc radius (ft) for a goalie / skater."""
    return GOALIE_TOKEN_R if goalie else SKATER_TOKEN_R


def _side_net_empty(side, positions, on_ice_ids, id_meta):
    meta = id_meta or {}
    pos_ids = {str(p) for p in (positions or {})}
    if on_ice_ids:
        ids = [str(i) for i in on_ice_ids if str(i) in pos_ids]
    else:
        ids = [p for p in pos_ids
               if (meta.get(p) or {}).get("team") == side]
    # A goalie token anywhere on the ice for this side = net occupied,
    # even if the on-ice list lags the positions.
    for p in pos_ids:
        m = meta.get(p) or {}
        if m.get("team") == side and m.get("goalie"):
            return False
    # Need a real unit of KNOWN skaters: partial/transient membership
    # or unknown meta (an unidentified token could be the goalie)
    # must never flash EN.
    if len(ids) < 4:
        return False
    for p in ids:
        m = meta.get(p)
        if not m or m.get("team") != side or m.get("goalie"):
            return False
    return True


def derive_net_empty(positions, on_ice_home, on_ice_away, id_meta):
    """(home_empty, away_empty) from membership + id_meta only.

    True for a side with >=4 known skaters on the ice and no goalie
    token in positions (pulled goalie / delayed-penalty extra man).
    Meta-missing or partial snapshots return False, never a guess.
    """
    return (_side_net_empty(0, positions, on_ice_home, id_meta),
            _side_net_empty(1, positions, on_ice_away, id_meta))


def strength_pill_text(home_skaters, away_skaters, home_abbr,
                       away_abbr, en_home=False, en_away=False):
    """Scorebug strength pill.  EN takes precedence over PP (a pulled
    goalie makes it 6v5, so the old PP-first elif hid EN forever);
    the skater count rides along so 6v5/6v4 still reads."""
    hs, aws = int(home_skaters or 0), int(away_skaters or 0)
    ha, aa = home_abbr or "HOM", away_abbr or "AWY"
    if en_home and en_away:
        return f"EN {ha}+{aa} nets empty · {hs}v{aws}"
    if en_home:
        return f"EN {ha} net empty · {hs}v{aws}"
    if en_away:
        return f"EN {aa} net empty · {aws}v{hs}"
    if hs <= 0 or aws <= 0 or (hs, aws) == (5, 5):
        return ""
    if hs > aws:
        return f"PP {ha} {hs}v{aws}"
    if aws > hs:
        return f"PP {aa} {aws}v{hs}"
    return f"{hs}v{aws}"


def separation_distance(radius_i, radius_j, corner=False):
    """Wanted centre distance in the readability pass: the pair's
    actual radii sum + a small gap (goalie+skater 3.1+2.45+0.35=5.9,
    vs the old flat 4.9 that overlapped goalies by construction).
    Corner piles keep their wider 5.7 floor."""
    want = float(radius_i) + float(radius_j) + 0.35
    return max(5.7, want) if corner else want


def bob_amplitude(goalie, wall_speed):
    """Stride-bob sway amplitude (ft).  Goalies never bob -- a
    shuffling/pulling goalie swaying like a skater read wrong."""
    if goalie:
        return 0.0
    return min(0.55, max(0.0, float(wall_speed or 0.0)) * 0.02)


class PhysicsVisualizer:
    """Live/replay physics presentation for one game."""

    def __init__(self, home_team=None, away_team=None):
        self.error = None
        self._engine = None
        self._latest_t = 0.0
        # Beta15 lane B: banner min-hold/priority queue (was a single
        # overwrite slot + cue-first bypass = BIG SAVE/HIT thrash).
        self._banners = BannerQueue()
        self._released_banner_seen = False
        self.label_mode = "numbers"
        # Beta9 perf: snapshot()+banner() in one pump used to call
        # engine.frame_at(latest_t) twice -- the deterministic scrub
        # path, which reconstructs state from the nearest 10s
        # checkpoint (and live feed() invalidates those checkpoints
        # within its 4s peek window, so every pump rebuilt from ~t=0:
        # measured 76+54ms/frame). Live frames now use the engine's
        # incremental playback_frame() (built for the render loop;
        # scores/carrier/event application identical, skater positions
        # may differ sub-foot by step alignment) and the frame is
        # cached per (t, feed count) so snapshot/banner share one.
        self._feed_seq = 0
        self._spatial = []  # beta16 authoritative snapshots (t, snap)
        self._frame_cache = None  # ((t, feed_seq), frame)
        try:
            from visualizer_engine import VisualizerEngine
            self._engine = VisualizerEngine(home_team, away_team)
            if home_team is not None:
                self._engine.register_team("home", home_team)
            if away_team is not None:
                self._engine.register_team("away", away_team)
        except Exception as e:  # fallback is caller's raw snapshot
            self.error = f"visualizer_engine unavailable: {e}"

    @property
    def available(self):
        return self._engine is not None or bool(self._spatial)

    def feed(self, ev):
        if not isinstance(ev, dict):
            return
        # Beta16 spatial authoritative: skate snapshots ARE the sim
        # state; render them directly, no PBP reconstruction (bees).
        if ev.get("spatial") and ev.get("type") == "skate":
            snap = {k: ev.get(k) for k in
                    ("positions","puck","puck_mode","possession_player",
                     "on_ice_home","on_ice_away","jobs")}
            snap["puck_carrier"] = ev.get("possession_player")
            snap["period"] = ev.get("period", 1)
            snap["clock"] = ev.get("clock", 0)
            snap["home_score"] = ev.get("home_score", 0)
            snap["away_score"] = ev.get("away_score", 0)
            snap["physics"] = True; snap["spatial"] = True
            self._spatial.append((float(ev.get("t") or 0.0), snap))
            if len(self._spatial) > 24000:
                # Keep the early game, at half the frames.
                del self._spatial[1:12000:2]
            self._feed_seq += 1
            self._latest_t = max(self._latest_t, float(ev.get("t") or 0.0))
            return
        if self._engine is None:
            return
        try:
            self._engine.feed(ev)
            self._feed_seq += 1
            t = ev.get("t")
            if isinstance(t, (int, float)) and t == t:
                self._latest_t = max(self._latest_t, float(t))
            # Beta11 lane G: no banner on feed -- events are fed ahead
            # of the presentation clock, so a feed-time banner shows
            # the future. WatchScreen calls note_released() when the
            # presentation clock reaches the event; engine cues in
            # banner() cover replay/scrub.
        except Exception as e:
            self.error = f"visualizer feed failed: {e}"
            self._engine = None

    def note_released(self, ev):
        """Presentation clock reached ev: arm its banner now."""
        if not isinstance(ev, dict):
            return
        et = str(ev.get("type") or "")
        if et not in _BANNER_KINDS:
            return
        who = banner_actor(ev)
        text = _BANNER_KINDS[et] + (f" — {who}" if who else "")
        self._released_banner_seen = True
        t = ev.get("t")
        key = (et, round(float(t), 3)) if isinstance(t, (int, float)) \
            else None
        self._banners.push(et, text, time.monotonic(), key=key)

    def snapshot_at(self, t):
        """Incremental frame at presentation time t (live path).

        snapshot(t) with explicit t is the deterministic scrub path
        (checkpoint reconstruction, ~10-70ms); the render loop needs
        playback_frame() advancing the live state by one frame slice.
        """
        self._latest_t = float(t)
        if self._spatial:
            return self._spatial_snapshot(float(t))
        if self._engine is None:
            return None
        return self.snapshot()

    def _spatial_snapshot(self, t):
        """Interpolate authoritative snapshots (pure renderer)."""
        sp = self._spatial
        if not sp:
            return None
        if t <= sp[0][0]:
            return dict(sp[0][1])
        if t >= sp[-1][0]:
            return dict(sp[-1][1])
        lo, hi = 0, len(sp)-1
        while lo < hi:
            mid = (lo+hi)//2
            if sp[mid][0] < t: lo = mid+1
            else: hi = mid
        t1, s1 = sp[lo]; t0, s0 = sp[lo-1]
        f = 0.0 if t1 <= t0 else (t-t0)/(t1-t0)
        out = dict(s1)
        pos = {}
        for pid, xy in (s1.get("positions") or {}).items():
            if not xy or xy[0] is None or xy[1] is None:
                continue
            p0 = (s0.get("positions") or {}).get(pid, xy)
            if not p0 or p0[0] is None or p0[1] is None:
                p0 = xy
            pos[pid] = (p0[0]+(xy[0]-p0[0])*f, p0[1]+(xy[1]-p0[1])*f)
        out["positions"] = pos
        p0, p1 = s0.get("puck") or (100,42.5), s1.get("puck") or (100,42.5)
        out["puck"] = (p0[0]+(p1[0]-p0[0])*f, p0[1]+(p1[1]-p0[1])*f)
        return out

    def load_events(self, events):
        if self._engine is None:
            return False
        try:
            self._engine.load_events(list(events or []))
            self._feed_seq += 1
            self._latest_t = float(self._engine.duration or 0.0)
            return True
        except Exception as e:
            self.error = f"visualizer load_events failed: {e}"
            self._engine = None
            return False

    def frame(self, t=None):
        if self._engine is None:
            return None
        live = t is None
        tt = self._latest_t if live else float(t)
        key = (tt, self._feed_seq)
        cached = self._frame_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        try:
            if live:
                # Incremental render-loop path (see __init__ note).
                self._engine.playhead = tt
                fr = self._engine.playback_frame()
            else:
                # Explicit t = scrub/seek: deterministic frame_at.
                fr = self._engine.frame_at(tt)
        except Exception as e:
            self.error = f"visualizer frame failed: {e}"
            return None
        self._frame_cache = (key, fr)
        return fr

    def snapshot(self, t=None):
        """Frame -> WatchScreen skate-snapshot shape (sim coords)."""
        fr = self.frame(t)
        if fr is None or not fr.players:
            return None
        try:
            from visualizer_engine import center_to_sim
            positions = {}
            for p in fr.players:
                if not p.on_ice:
                    continue
                positions[p.pid] = center_to_sim(p.x, p.y)
            if not positions:
                return None
            return {
                "positions": positions,
                "on_ice_home": list(fr.on_ice_home),
                "on_ice_away": list(fr.on_ice_away),
                "possession_player": fr.carrier_id,
                "puck_carrier": fr.puck.carrier_id,
                "puck_mode": fr.puck.mode,
                "flight_kind": fr.puck.flight_kind,
                "puck": center_to_sim(fr.puck.x, fr.puck.y),
                "puck_z": fr.puck.z,
                "home_score": fr.home_score,
                "away_score": fr.away_score,
                "period": fr.period,
                "clock": fr.clock_remaining,
                "goalie_pulled_home": fr.goalie_pulled_home,
                "goalie_pulled_away": fr.goalie_pulled_away,
                "physics": True,
            }
        except Exception as e:
            self.error = f"visualizer snapshot failed: {e}"
            return None

    def banner(self, t=None):
        """Active banner text ('' when none).

        Beta15 lane B: released events are the live authority and go
        through BannerQueue (min-hold/priority/cooldown).  Engine cues
        used to bypass that entirely and win over the released banner,
        so cue expiry (game-time) flipping against the wall-time
        released banner was half the thrash.  Cues now feed the same
        queue, and only on the scrub/replay path (explicit t, or no
        released banner yet) where there is no release stream.
        """
        now = time.monotonic()
        if t is not None or not self._released_banner_seen:
            fr = self.frame(t)
            if fr is not None:
                for cue in fr.cues or ():
                    kind = str(getattr(cue, "kind", "") or "")
                    if kind not in _BANNER_KINDS:
                        continue
                    label = getattr(cue, "label", "") or ""
                    if label.lower() in ("hit", "goal", "save", "fight",
                                         "unknown"):
                        label = ""
                    text = _BANNER_KINDS[kind] + (
                        f" — {label}" if label else "")
                    self._banners.push(
                        kind, text, now,
                        key=(kind, round(float(cue.t), 3)))
        return self._banners.current(now)

    def cycle_label_mode(self):
        i = LABEL_MODES.index(self.label_mode)
        self.label_mode = LABEL_MODES[(i + 1) % len(LABEL_MODES)]
        return self.label_mode

    def big_moments(self):
        if self._engine is None:
            return []
        try:
            return list(self._engine.big_moments() or [])
        except Exception:
            return []
