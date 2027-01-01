"""visualizer_engine.py -- presentation-only motion / event / replay engine.

Slice B.  This module is a *view* of the authoritative simulation stream
(``simulation.GameSim._emit_pbp`` / ``pbp_listeners``); it never decides an
outcome, never touches sim state, and imports nothing from the sim or the
Tk visualizer.  Feed it the same event dicts ``pbp_visual_sim`` consumes
and it produces deterministic frames a renderer can draw:

    eng = VisualizerEngine(home_team, away_team)   # names or Team objects
    eng.register_team("home", home_team)           # optional, for roles
    eng.register_team("away", away_team)
    sim.pbp_listeners.append(eng.feed)             # live, or:
    eng.load_events(recorded_events)               # recorded replay
    frame = eng.advance(real_dt)                   # playback clock
    frame = eng.frame_at(t)                        # pure scrub / rewind
    eng.pause(); eng.set_speed(2); eng.seek_fraction(0.5)
    eng.jump_to_next_big_moment(lead_in=6.0)

Determinism contract
--------------------
For a fixed recorded event stream (and fixed roster registration),
``frame_at(t)`` is a pure function of ``t``: no wall clock, no ``random``,
all jitter derived from a stable hash of the event's content
fingerprint, all iteration in sorted/stable order.  Events are stored
in canonical (t, type-priority, fingerprint) order and exact duplicates
are dropped at ingest, so the same event *set* presents identically
regardless of arrival order, live feeding vs recorded replay, or
scrub direction.  Ingest sanitizes untrusted payloads (corrupt types,
NaN/inf, unhashable ids, string positions, absurd timestamps) instead
of raising: a bad event degrades to cue-only or is dropped, and
duration is always bounded.
One honest caveat, inherited from ``pbp_visual_sim``: a shot flight is
*aimed* using the already-recorded outcome event that follows it
(goal -> inside the mouth, save -> on the goalie, block -> on the
blocker, miss -> wide).  In live mode that outcome may not have been fed
yet; the flight then aims at the net and is retargeted when the outcome
arrives.  Outcomes, scores and possession are never invented -- they are
copied from the stream.

Puck continuity / boards contract
---------------------------------
Outside stoppage resets (faceoff, period start, penalty shot, shootout
attempt -- where the stream itself re-spots the puck), the puck is never
teleported: every event either leaves it where it is or launches /
retargets an accel-capped flight from its current position and velocity
(reconciliation flights cover authoritative spots that disagree with the
presented puck).  Flight speed is capped per kind (see PUCK_SPEED_CAPS)
as a *peak*, with a smooth accel/brake profile -- the old ease-out
interpolation peaked at twice its average speed and jumped position when
retargeted.  The boards are hard: the puck banks/rims off them (corner
arc included), skaters slide along them, and both nets are obstacles
except for goal-mouth entry.  The puck only leaves the rink on an
explicit over-glass/out-of-play missed-shot event; otherwise a miss
hits the boards and rims.

Coordinates / rink_geometry adapter
----------------------------------
All public coordinates are FEET on a 200 x 85 rink with ORIGIN AT CENTER
ICE, matching the assumed ``rink_geometry`` convention:

    x in [-100, 100]   home defends x=-89, attacks x=+89 (away mirrored)
    y in [-42.5, 42.5] home bench on the -y boards, away bench on +y

The simulation / legacy visualizer instead use corner-origin coordinates
x in [0, 200], y in [0, 85] (home net x=11, away net x=189).  The adapter
is a pure translation, applied to every authoritative position on ingest
and available for renderers that still draw in sim space:

    center = sim_to_center(x, y) == (x - 100.0, y - 42.5)
    sim    = center_to_sim(x, y) == (x + 100.0, y + 42.5)

If ``rink_geometry`` lands with a corner origin instead, renderers should
pass frame positions through ``center_to_sim`` (== ``to_rink_geometry(p,
origin="corner")``); nothing else in this engine changes.

Authoritative stream consumed (simulation.py `_emit_pbp`)
---------------------------------------------------------
Every event: ``type, period, clock (s remaining), elapsed, t (game s),
home_score, away_score`` plus payload.  The motion-relevant payloads:

    skate      positions {pid: (x,y)}, puck (x,y), possession_player (pid),
               on_ice_home/on_ice_away [pid] (skaters only; goalies are
               inferred from `positions`), jobs {pid: code},
               phases {team_name: code}
    pass       passer/receiver/interceptor (Player), passer_pos,
               receiver_pos, completed, kind, attacking_team
    shot       shooter, shooter_pos, attacking_team, shot_type, location
    goal/save/blocked_shot/missed_shot   outcome of the preceding shot
               (blocked/missed carry shooter_pos and no preceding `shot`)
    hit        hitting_player, target_player, hit_type, result, impact
    battle     player_a, player_b, winner, puck_spot, winner_team
    faceoff    winner_team, winner_player, home_center, away_center,
               zone, outcome, faceoff_x, faceoff_y
    penalty / delayed_penalty / penalty_shot / goalie_freeze
    goalie_pulled / goalie_back / delayed_extra_attacker
    icing / offside / fight / brawl / milestone / period_* / game_* /
    shootout_* / tactics_change / coach_order / unknown (cue-only)

There is no explicit line-change or rebound event in the stream: line
changes are derived by diffing consecutive authoritative on-ice units,
and a rebound is presented after a save unless the next puck event is a
freeze/faceoff (covered puck).  Explicit ``line_change`` / ``rebound``
events are also accepted if the sim ever emits them (see
``_apply_line_change`` / ``_apply_rebound`` for the accepted payloads).
"""

from __future__ import annotations

import copy
import hashlib
import math
import threading
from dataclasses import dataclass, field

__all__ = [
    "VisualizerEngine", "Frame", "PlayerFrame", "PuckFrame", "Cue",
    "Moment", "PlayerInfo", "formation_slots", "assign_formation",
    "sim_to_center", "center_to_sim", "to_rink_geometry",
    "clamp_boards", "BIG_MOMENT_TYPES", "PresentationSync",
    "visual_duration_game_s", "PRESENT_BASE_RATE",
    "RINK_LENGTH_FT", "RINK_WIDTH_FT", "GOAL_X_FT", "BLUE_LINE_X_FT",
]

# ---------------------------------------------------------------------------
# Rink geometry (feet, origin at center ice -- see module docstring)
# ---------------------------------------------------------------------------
RINK_LENGTH_FT = 200.0
RINK_WIDTH_FT = 85.0
HALF_LENGTH_FT = RINK_LENGTH_FT / 2.0          # 100
HALF_WIDTH_FT = RINK_WIDTH_FT / 2.0            # 42.5
GOAL_X_FT = 89.0                               # goal lines 11 ft off boards
BLUE_LINE_X_FT = 25.0                          # 50 ft neutral zone
CORNER_RADIUS_FT = 28.0
END_FACEOFF_X_FT = 69.0                        # end-zone dots, 20 ft from net
END_FACEOFF_Y_FT = 22.0


def sim_to_center(x, y):
    """Corner-origin sim coords (0..200, 0..85) -> center-origin feet."""
    return (float(x) - HALF_LENGTH_FT, float(y) - HALF_WIDTH_FT)


def center_to_sim(x, y):
    """Center-origin feet -> corner-origin sim coords (0..200, 0..85)."""
    return (float(x) + HALF_LENGTH_FT, float(y) + HALF_WIDTH_FT)


def to_rink_geometry(point, origin="center"):
    """Adapt a center-origin point to rink_geometry's origin convention."""
    x, y = point
    if origin == "center":
        return (float(x), float(y))
    if origin in ("corner", "sim", "legacy"):
        return center_to_sim(x, y)
    raise ValueError("origin must be 'center' or 'corner', got %r" % (origin,))


def clamp_boards(x, y, margin=1.5):
    """Project (x, y) onto the legal ice: 200x85, 28 ft rounded corners.

    Degenerate inputs saturate (matching rink_geometry.clamp_to_ice):
    margin clamps to [0, 42.5] and a NaN coordinate falls back to center
    ice on that axis, so the result is always finite and on the ice."""
    margin = 0.0 if math.isnan(margin) else \
        min(HALF_WIDTH_FT, max(0.0, float(margin)))
    x = 0.0 if math.isnan(x) else float(x)
    y = 0.0 if math.isnan(y) else float(y)
    x = min(HALF_LENGTH_FT - margin, max(-HALF_LENGTH_FT + margin, x))
    y = min(HALF_WIDTH_FT - margin, max(-HALF_WIDTH_FT + margin, y))
    r = CORNER_RADIUS_FT
    for cx in (-(HALF_LENGTH_FT - r), HALF_LENGTH_FT - r):
        for cy in (-(HALF_WIDTH_FT - r), HALF_WIDTH_FT - r):
            if (x < cx) == (cx < 0) and (y < cy) == (cy < 0):
                dx, dy = x - cx, y - cy
                d = math.hypot(dx, dy)
                lim = r - margin
                if d > lim and d > 0:
                    s = lim / d
                    x, y = cx + dx * s, cy + dy * s
    return (x, y)


# Net footprint (feet, center origin): 6 ft wide, 40 in deep behind the
# goal line (rink_geometry.NET_DEPTH_FT / GOAL_WIDTH_FT).
NET_DEPTH_FT = 40.0 / 12.0
NET_HALF_WIDTH_FT = 3.0
PUCK_RADIUS_FT = 0.25
PLAYER_RADIUS_FT = 1.15


def _board_contact(x, y, margin):
    """(penetration, nx, ny) of the worst boards violation, or None.

    The legal region is the rounded rectangle inset by `margin`; the
    outward normal is axis-aligned on the straight boards and radial on
    the 28 ft corner arcs, which is what makes a rim follow the corner
    instead of pinning to a chord."""
    lx, ly = HALF_LENGTH_FT - margin, HALF_WIDTH_FT - margin
    if -lx <= x <= lx and -ly <= y <= ly and \
            (abs(x) <= HALF_LENGTH_FT - CORNER_RADIUS_FT or
             abs(y) <= HALF_WIDTH_FT - CORNER_RADIUS_FT):
        return None                    # fast path: clearly inside
    best = None
    for pen, nx, ny in ((x - lx, 1.0, 0.0), (-lx - x, -1.0, 0.0),
                        (y - ly, 0.0, 1.0), (-ly - y, 0.0, -1.0)):
        if pen > 0 and (best is None or pen > best[0]):
            best = (pen, nx, ny)
    r = CORNER_RADIUS_FT - margin
    for cx in (-(HALF_LENGTH_FT - CORNER_RADIUS_FT),
               HALF_LENGTH_FT - CORNER_RADIUS_FT):
        for cy in (-(HALF_WIDTH_FT - CORNER_RADIUS_FT),
                   HALF_WIDTH_FT - CORNER_RADIUS_FT):
            if (x < cx) == (cx < 0) and (y < cy) == (cy < 0) \
                    and abs(x) > abs(cx) and abs(y) > abs(cy):
                dx, dy = x - cx, y - cy
                d = math.hypot(dx, dy)
                if d > r and d > 0 and (best is None or d - r > best[0]):
                    best = (d - r, dx / d, dy / d)
    return best


def _collide_boards(x, y, vx, vy, margin, restitution, friction):
    """Hard boards: project back inside, reflect the normal velocity
    component scaled by `restitution` (0 = kill it, players slide) and
    bleed `friction` of the tangential component (rimming puck)."""
    hit = False
    for _ in range(2):
        contact = _board_contact(x, y, margin)
        if contact is None:
            break
        pen, nx, ny = contact
        x, y = x - nx * pen, y - ny * pen
        vn = vx * nx + vy * ny
        if vn > 0:
            tx, ty = vx - vn * nx, vy - vn * ny
            vx = -restitution * vn * nx + (1.0 - friction) * tx
            vy = -restitution * vn * ny + (1.0 - friction) * ty
        hit = True
    return x, y, vx, vy, hit


NET_HEIGHT_FT = 4.0
NET_POST_RADIUS_FT = (2.0 + 3.0 / 8.0) / 24.0   # 2-3/8 in OD tube
NET_POST_CENTER_Y_FT = NET_HALF_WIDTH_FT + NET_POST_RADIUS_FT
NET_CROSSBAR_Z_FT = NET_HEIGHT_FT + NET_POST_RADIUS_FT
NET_TOP_BACK_Z_FT = 2.25       # top netting slopes down to the back frame
NET_FRAME_HALF_WIDTH_FT = NET_POST_CENTER_Y_FT + NET_POST_RADIUS_FT


def _net_sign_at(x, y):
    """+1/-1 if (x, y) is inside that net's footprint, else None."""
    if abs(y) < NET_HALF_WIDTH_FT and \
            GOAL_X_FT < abs(x) < GOAL_X_FT + NET_DEPTH_FT:
        return 1.0 if x > 0 else -1.0
    return None


def _net_top_z(u):
    """Height of the top netting at depth coordinate u (89..92.33)."""
    f = min(1.0, max(0.0, (u - GOAL_X_FT) / NET_DEPTH_FT))
    return NET_HEIGHT_FT + (NET_TOP_BACK_Z_FT - NET_HEIGHT_FT) * f


def _seg_seg_t(p0, p1, a, b):
    """Earliest t in [0,1] where segment p0->p1 crosses segment a->b."""
    rx, ry = p1[0] - p0[0], p1[1] - p0[1]
    sx, sy = b[0] - a[0], b[1] - a[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-12:
        return None
    qx, qy = a[0] - p0[0], a[1] - p0[1]
    t = (qx * sy - qy * sx) / den
    u = (qx * ry - qy * rx) / den
    if -1e-9 <= t <= 1.0 and -1e-9 <= u <= 1.0:
        return min(1.0, max(0.0, t))
    return None


def _seg_circle_t(p0, p1, center, radius):
    """Earliest t where segment p0->p1 touches a circle, or None."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    fx, fy = p0[0] - center[0], p0[1] - center[1]
    c = fx * fx + fy * fy - radius * radius
    if c < 0.0:
        return 0.0          # starts inside the tube: contact now, push out
    a = dx * dx + dy * dy
    if a < 1e-12:
        return None
    b = 2.0 * (fx * dx + fy * dy)
    disc = b * b - 4.0 * a * c
    if disc < 0.0:
        return None
    root = math.sqrt(disc)
    for t in ((-b - root) / (2.0 * a), (-b + root) / (2.0 * a)):
        if 1e-7 < t <= 1.0:
            return t
    return None


def _reflect(vx, vy, vz, nx, ny, nz, restitution, friction):
    vn = vx * nx + vy * ny + vz * nz
    if vn >= 0.0:
        return vx, vy, vz
    tx, ty, tz = vx - vn * nx, vy - vn * ny, vz - vn * nz
    keep = 1.0 - friction
    return (-restitution * vn * nx + keep * tx,
            -restitution * vn * ny + keep * ty,
            -restitution * vn * nz + keep * tz)


def _sweep_net_puck(x0, y0, z0, x1, y1, z1, vx, vy, vz,
                    exit_ok=False, dt=1.0 / 60.0):
    """Continuous (swept) puck-vs-net collision for one substep.

    The whole segment p0->p1 is tested, so a 72 ft/s shot cannot tunnel
    through a post, the crossbar, or the side/back/top netting between
    frames -- including a long segment that crosses the mouth and reaches
    the back netting in the same step, a side-to-side segment through the
    frame, and diagonal cuts around the back/side/top corners (the offset
    netting planes meet at the corners).  Entry is only through the goal
    mouth: between the post inside faces and under the crossbar.  Inside,
    the netting catches and decelerates the puck; it can leave only back
    through the mouth and only when `exit_ok` (rebound/wraparound play,
    not a scored goal settling).  A puck starting in penetration (inside
    a post/bar tube or past a netting offset plane) is pushed back out
    to the surface instead of sailing through.  Resting contact (small
    normal impact, e.g. lying on the top netting under gravity) kills
    only the normal component with light friction, so the puck slides
    off instead of gluing to the netting.  Returns
    (x, y, z, vx, vy, vz, hit_kind_or_None) with z floored at the ice."""
    # Fast path: segment AABB nowhere near either net.  (Endpoint tests
    # are not enough: a side-to-side segment has both endpoints outside
    # the frame width yet crosses the whole net.)
    if max(y0, y1) < -(NET_FRAME_HALF_WIDTH_FT + 1.0) or \
            min(y0, y1) > NET_FRAME_HALF_WIDTH_FT + 1.0 or \
            (max(x0, x1) < GOAL_X_FT - 1.0
             and min(x0, x1) > -(GOAL_X_FT - 1.0)):
        return x1, y1, max(0.0, z1), vx, vy, vz, None
    hit_kind = None
    px, py, pz = x0, y0, z0
    remaining = 1.0
    for _ in range(6):
        dx, dy, dz = (x1 - px) * remaining, (y1 - py) * remaining, \
            (z1 - pz) * remaining
        # After a reflection the intended endpoint no longer applies:
        # travel the remaining fraction along the new velocity instead.
        if hit_kind is not None:
            dx, dy, dz = vx * dt * remaining, vy * dt * remaining, \
                vz * dt * remaining
        ex, ey, ez = px + dx, py + dy, pz + dz
        # best: (t, kind, nx, ny, nz, restitution, friction, push_xyz)
        best = None

        def offer(cand):
            nonlocal best
            if best is None or cand[0] < best[0]:
                best = cand

        for s in (1.0, -1.0):
            u0, u1 = s * px, s * ex
            if max(u0, u1) < GOAL_X_FT - 0.6 or \
                    min(u0, u1) > GOAL_X_FT + NET_DEPTH_FT + 0.6:
                continue
            back = GOAL_X_FT + NET_DEPTH_FT
            r = PUCK_RADIUS_FT
            inside = GOAL_X_FT < u0 < back and \
                abs(py) < NET_HALF_WIDTH_FT and pz < _net_top_z(u0) + 0.3
            # Does this segment cross the goal-line plane, and cleanly?
            # A clean entry means the inside netting planes govern the
            # rest of the segment even though it starts outside (a long
            # step can cross the mouth and reach the back netting).
            front_t = front_cy = front_cz = None
            entering = exiting = clean_mouth = False
            if (u0 - GOAL_X_FT) * (u1 - GOAL_X_FT) < 0.0:
                front_t = (GOAL_X_FT - u0) / (u1 - u0)
                front_cy = py + (ey - py) * front_t
                front_cz = pz + (ez - pz) * front_t
                entering = u1 > u0
                exiting = not entering
                clean_mouth = abs(front_cy) <= NET_HALF_WIDTH_FT - r and \
                    front_cz <= NET_HEIGHT_FT - r
            inside_eff = inside or (entering and clean_mouth)
            # Posts: vertical cylinders at the goal line.
            if min(pz, ez) < NET_CROSSBAR_Z_FT + r:
                for py_post in (-NET_POST_CENTER_Y_FT,
                                NET_POST_CENTER_Y_FT):
                    t = _seg_circle_t((u0, py), (u1, ey),
                                      (GOAL_X_FT, py_post),
                                      NET_POST_RADIUS_FT + r)
                    if t is not None:
                        cu = u0 + (u1 - u0) * t
                        cy = py + (ey - py) * t
                        nx, ny = cu - GOAL_X_FT, cy - py_post
                        d = math.hypot(nx, ny)
                        if d < 1e-9:      # dead centre: bounce back out
                            nx, ny, d = -s * vx, -vy, \
                                math.hypot(vx, vy) or 1.0
                            nx, ny = nx / d, ny / d
                            push = (s * (GOAL_X_FT + nx * s
                                         * (NET_POST_RADIUS_FT + r)),
                                    py_post + ny * (NET_POST_RADIUS_FT + r),
                                    pz)
                            offer((t, "post", nx, ny, 0.0, 0.60, 0.05,
                                   push))
                        else:
                            push = None
                            if t == 0.0:  # started inside the tube
                                push = (s * (GOAL_X_FT + nx / d
                                             * (NET_POST_RADIUS_FT + r)),
                                        py_post + ny / d
                                        * (NET_POST_RADIUS_FT + r), pz)
                            offer((t, "post", s * nx / d, ny / d, 0.0,
                                   0.60, 0.05, push))
            # Crossbar: horizontal cylinder across the mouth.
            if abs(py) < NET_FRAME_HALF_WIDTH_FT + r or \
                    abs(ey) < NET_FRAME_HALF_WIDTH_FT + r:
                t = _seg_circle_t((u0, pz), (u1, ez),
                                  (GOAL_X_FT, NET_CROSSBAR_Z_FT),
                                  NET_POST_RADIUS_FT + r)
                if t is not None:
                    cy = py + (ey - py) * t
                    if abs(cy) <= NET_POST_CENTER_Y_FT + r:
                        cu = u0 + (u1 - u0) * t
                        cz = pz + (ez - pz) * t
                        nx, nz = cu - GOAL_X_FT, cz - NET_CROSSBAR_Z_FT
                        d = math.hypot(nx, nz)
                        if d < 1e-9:
                            nx, nz, d = -s * vx, -vz, \
                                math.hypot(vx, vz) or 1.0
                            nx, nz = nx / d, nz / d
                            push = (s * (GOAL_X_FT + nx * s
                                         * (NET_POST_RADIUS_FT + r)), py,
                                    NET_CROSSBAR_Z_FT
                                    + nz * (NET_POST_RADIUS_FT + r))
                            offer((t, "crossbar", nx, 0.0, nz,
                                   0.60, 0.05, push))
                        else:
                            push = None
                            if t == 0.0:
                                push = (s * (GOAL_X_FT + nx / d
                                             * (NET_POST_RADIUS_FT + r)),
                                        py,
                                        NET_CROSSBAR_Z_FT + nz / d
                                        * (NET_POST_RADIUS_FT + r))
                            offer((t, "crossbar", s * nx / d, 0.0, nz / d,
                                   0.60, 0.05, push))
            # Side netting planes (offset by puck radius on the side the
            # puck occupies).  The segment runs to back+r so the side and
            # back offset planes meet at the corner -- a diagonal cut
            # around the corner cannot slip between their endpoints.
            for side_y in (-NET_HALF_WIDTH_FT, NET_HALF_WIDTH_FT):
                if inside_eff:
                    plane = side_y - math.copysign(r, side_y)
                elif abs(py) > NET_HALF_WIDTH_FT:
                    plane = side_y + math.copysign(r, side_y)
                else:
                    plane = side_y - math.copysign(r, side_y)
                t = _seg_seg_t((u0, py), (u1, ey),
                               (GOAL_X_FT - 0.05, plane),
                               (back + r, plane))
                if t is not None:
                    cz = pz + (ez - pz) * t
                    cu = u0 + (u1 - u0) * t
                    # Inside, only below the top band (a puck resting
                    # on top must roll off the side/back edge, not be
                    # stopped by the netting plane extension).
                    z_lim = _net_top_z(cu) - r + 0.01 if inside_eff \
                        else _net_top_z(cu) + r
                    if cz <= z_lim:
                        ny = -math.copysign(1.0, side_y) if inside_eff \
                            else math.copysign(1.0, side_y)
                        offer((t, "side_netting", 0.0, ny, 0.0,
                               0.08, 0.45, None))
            # Back netting plane (segment widened to half+r, same corner
            # reasoning as the side planes).
            plane = back - r if inside_eff else back + r
            t = _seg_seg_t((u0, py), (u1, ey),
                           (plane, -(NET_HALF_WIDTH_FT + r)),
                           (plane, NET_HALF_WIDTH_FT + r))
            if t is not None:
                cz = pz + (ez - pz) * t
                z_lim = NET_TOP_BACK_Z_FT - r + 0.01 if inside_eff \
                    else NET_TOP_BACK_Z_FT + r
                if cz <= z_lim:
                    offer((t, "back_netting",
                           -s if inside_eff else s, 0.0, 0.0,
                           0.08, 0.45, None))
            # Top netting: sloped plane over the footprint.  Test the
            # sub-segment actually over the footprint (slab interval in
            # u and y), so a diagonal drop entering the footprint from
            # beside/behind the net still crosses the top plane inside.
            ta, tb = 0.0, 1.0
            ok = True
            for p, dlt, lo, hi in (
                    (u0, u1 - u0, GOAL_X_FT, back),
                    (py, ey - py, -NET_HALF_WIDTH_FT, NET_HALF_WIDTH_FT)):
                if abs(dlt) < 1e-12:
                    if p < lo or p > hi:
                        ok = False
                        break
                    continue
                t_lo, t_hi = (lo - p) / dlt, (hi - p) / dlt
                if t_lo > t_hi:
                    t_lo, t_hi = t_hi, t_lo
                ta, tb = max(ta, t_lo), min(tb, t_hi)
                if ta > tb:
                    ok = False
                    break
            if ok and tb > ta:
                def _top_h(tt, off):
                    uu = u0 + (u1 - u0) * tt
                    return (pz + (ez - pz) * tt) - (_net_top_z(uu) + off)
                ua = u0 + (u1 - u0) * ta
                za = pz + (ez - pz) * ta
                off = r if za >= _net_top_z(ua) else -r
                ha, hb = _top_h(ta, off), _top_h(tb, off)
                slope = (NET_TOP_BACK_Z_FT - NET_HEIGHT_FT) / NET_DEPTH_FT
                nz = 1.0 / math.hypot(slope, 1.0)
                nu = -slope * nz
                if ta > 0.0 and off > 0.0 and -2.0 * r < ha < 0.0:
                    # Enters the footprint already inside the top
                    # netting band (diagonal over the side/back top
                    # edge): contact at the footprint edge, pushed up.
                    offer((ta, "top_netting", s * nu, 0.0, nz,
                           0.08, 0.45,
                           (s * ua, py + (ey - py) * ta,
                            _net_top_z(ua) + r)))
                elif ha != hb and ((ha <= 0.0 <= hb)
                                   or (hb <= 0.0 <= ha)):
                    t = ta + (tb - ta) * ha / (ha - hb)
                    if ha < 0.0 or (ha == 0.0 and off < 0.0):
                        nu, nz = -nu, -nz   # inside, hitting underside
                    offer((t, "top_netting", s * nu, 0.0, nz,
                           0.08, 0.45, None))
            # Penetration resolves: starting past a netting offset plane
            # (landed there last step) must not escape through it.
            if inside and pz < _net_top_z(u0) - r \
                    and abs(py) > NET_HALF_WIDTH_FT - r:
                sy = math.copysign(1.0, py)
                offer((0.0, "side_netting", 0.0, -sy, 0.0, 0.08, 0.45,
                       (px, sy * (NET_HALF_WIDTH_FT - r), pz)))
            if inside and pz < _net_top_z(u0) - r and u0 > back - r:
                offer((0.0, "back_netting", -s, 0.0, 0.0, 0.08, 0.45,
                       (s * (back - r), py, pz)))
            if GOAL_X_FT < u0 < back and abs(py) < NET_HALF_WIDTH_FT:
                top_z = _net_top_z(u0)
                if top_z - r < pz < top_z + r:
                    above = pz >= top_z
                    slope = (NET_TOP_BACK_Z_FT - NET_HEIGHT_FT) / \
                        NET_DEPTH_FT
                    nz = 1.0 / math.hypot(slope, 1.0)
                    nu = -slope * nz
                    if not above:
                        nu, nz = -nu, -nz
                    offer((0.0, "top_netting", s * nu, 0.0, nz,
                           0.08, 0.45,
                           (px, py, top_z + r if above else top_z - r)))
            # Front plane: mouth entry/exit rules.  Crossing u=89 with
            # the whole puck between posts and under the bar is a goal
            # entry (or a legal exit when exit_ok); anything else that
            # reaches the front plane inside the frame width is frame /
            # skirt / netting and is rejected.
            if front_t is not None:
                if abs(front_cy) < NET_FRAME_HALF_WIDTH_FT and \
                        front_cz < NET_CROSSBAR_Z_FT + r:
                    if entering and clean_mouth:
                        pass           # goal: enters, netting catches
                    elif exiting and clean_mouth and exit_ok:
                        pass           # wraparound / rebound out
                    elif exiting and inside:
                        offer((front_t, "front_netting", s, 0.0, 0.0,
                               0.08, 0.45, None))
                    elif entering and not clean_mouth and \
                            abs(front_cy) < NET_HALF_WIDTH_FT + r:
                        offer((front_t, "frame", -s, 0.0, 0.0,
                               0.35, 0.20, None))
        if best is None:
            px, py, pz = ex, ey, ez
            break
        t, kind, nx, ny, nz, rest, fric, push = best
        if t == 0.0 and hit_kind is not None and push is None:
            # Second t=0 contact in one sweep (resting on the netting):
            # velocity was already reflected by the first contact, so
            # travel the remaining segment instead of re-hitting the
            # same surface until the iteration budget runs out frozen.
            px, py, pz = ex, ey, ez
            break
        if push is not None:
            px, py, pz = push
        else:
            px, py, pz = px + dx * t, py + dy * t, pz + dz * t
        # Nudge off the surface so the next sweep does not re-hit it.
        px, py, pz = px + nx * 1e-4, py + ny * 1e-4, pz + nz * 1e-4
        vn = vx * nx + vy * ny + vz * nz
        resting = kind.endswith("netting") and abs(vn) < 3.0
        if resting:
            rest, fric = 0.0, 0.0
        vx, vy, vz = _reflect(vx, vy, vz, nx, ny, nz, rest, fric)
        if resting and kind == "top_netting" and nz > 0.0:
            # Lying on the sloped top netting: gravity's tangential
            # component rolls it down-slope toward the back frame
            # instead of leaving it glued where it landed.
            vx += (1.0 if nx >= 0.0 else -1.0) * 13.0 * dt
        if kind.endswith("netting") and not resting:
            vx, vy, vz = vx * 0.55, vy * 0.55, vz * 0.55
        hit_kind = kind
        remaining *= (1.0 - t)
        if remaining < 1e-6:
            break
    # Final containment: an extreme-speed step can land a puck centre
    # past a side/back offset plane in the top band (where the plane
    # tests deliberately let a resting puck roll off).  Inside the
    # footprint below the top netting, clamp to the netting offsets.
    for s in (1.0, -1.0):
        u = s * px
        if GOAL_X_FT < u < GOAL_X_FT + NET_DEPTH_FT \
                and abs(py) < NET_HALF_WIDTH_FT \
                and pz < _net_top_z(u):
            if abs(py) > NET_HALF_WIDTH_FT - PUCK_RADIUS_FT:
                py = math.copysign(NET_HALF_WIDTH_FT - PUCK_RADIUS_FT, py)
                if vy * py > 0.0:
                    vy = 0.0
            if u > GOAL_X_FT + NET_DEPTH_FT - PUCK_RADIUS_FT:
                px = s * (GOAL_X_FT + NET_DEPTH_FT - PUCK_RADIUS_FT)
                if s * vx > 0.0:
                    vx = 0.0
    if pz < 0.0:
        pz = 0.0
        if vz < 0.0:
            vz = -vz * 0.35 if vz < -2.0 else 0.0
    return px, py, pz, vx, vy, vz, hit_kind


def _sweep_net_player(x0, y0, x1, y1, vx, vy, margin, dt=1.0 / 15.0):
    """Continuous player-vs-net: the whole frame incl. mouth is solid.

    Swept segment vs expanded net rectangle; on contact the normal
    velocity is killed and the tangential remainder slides around the
    frame.  Starting exactly on the expanded boundary moving in is a
    contact at t=0 (the slide contact point), not a free pass inside.
    Starting inside (authoritative drift / spawn in the crease) pushes
    out the shallowest face -- the smallest correction, never a teleport
    across the frame -- then travels the remaining step with the inward
    velocity killed.  Returns (x, y, vx, vy, hit)."""
    px, py = x0, y0
    remaining = 1.0
    hit = False
    for _ in range(4):
        dx, dy = (x1 - x0) * remaining, (y1 - y0) * remaining
        if hit:
            dx, dy = vx * dt * remaining, vy * dt * remaining
        ex, ey = px + dx, py + dy
        best = None
        resolved_inside = False
        for s in (1.0, -1.0):
            u0, u1 = s * px, s * ex
            lo_u = GOAL_X_FT - margin
            hi_u = GOAL_X_FT + NET_DEPTH_FT + margin
            lo_y = -(NET_HALF_WIDTH_FT + margin)
            hi_y = NET_HALF_WIDTH_FT + margin
            if lo_u < u0 < hi_u and lo_y < py < hi_y:
                # Already inside expanded frame: exit via shallowest
                # face, kill the inward normal velocity, then keep
                # travelling (do not fall through to the raw endpoint).
                faces = ((u0 - lo_u, -1.0, 0.0),
                         (hi_u - u0, 1.0, 0.0),
                         (py - lo_y, 0.0, -1.0),
                         (hi_y - py, 0.0, 1.0))
                pen, nu, ny = min(faces)
                px = s * (u0 + nu * pen) + s * nu * 1e-4
                py = py + ny * pen + ny * 1e-4
                vu = s * vx
                vn = vu * nu + vy * ny
                if vn < 0.0:
                    vu, vy = vu - vn * nu, vy - vn * ny
                    vx = s * vu
                hit = True
                resolved_inside = True
                break
            # Slab entry test.
            tmin, tmax, normal = 0.0, 1.0, None
            ok = True
            for p, d, lo, hi, axis in ((u0, u1 - u0, lo_u, hi_u, "u"),
                                       (py, ey - py, lo_y, hi_y, "y")):
                if abs(d) < 1e-12:
                    if p < lo or p > hi:
                        ok = False
                        break
                    continue
                ta, tb = (lo - p) / d, (hi - p) / d
                n_sign = -1.0
                if ta > tb:
                    ta, tb, n_sign = tb, ta, 1.0
                # ta == tmin == 0 is starting on the boundary moving
                # in: a contact, not a pass.  (Moving out from the
                # boundary gives ta < 0 after the swap, so no hit.)
                if ta >= tmin:
                    tmin, normal = ta, (axis, n_sign)
                tmax = min(tmax, tb)
                if tmin > tmax:
                    ok = False
                    break
            if ok and normal is not None and 0.0 <= tmin <= 1.0:
                axis, n_sign = normal
                nx, ny = (s * n_sign, 0.0) if axis == "u" \
                    else (0.0, n_sign)
                if best is None or tmin < best[0]:
                    best = (tmin, nx, ny)
        if resolved_inside:
            continue
        if best is None:
            px, py = ex, ey
            break
        t, nx, ny = best
        px, py = px + dx * t + nx * 1e-4, py + dy * t + ny * 1e-4
        vn = vx * nx + vy * ny
        if vn < 0.0:
            vx, vy = vx - vn * nx, vy - vn * ny
        hit = True
        remaining *= (1.0 - t)
        if remaining < 1e-6:
            break
    return px, py, vx, vy, hit


def _collide_net(x, y, vx, vy, margin, restitution, friction,
                 exit_ok=False):
    """Compatibility wrapper: discrete resolve via a zero-length sweep
    from just outside the frame is unsafe, so resolve penetration
    directly (players: solid frame; puck: netting containment)."""
    if margin > PUCK_RADIUS_FT + 0.01:
        return _sweep_net_player(x, y, x, y, vx, vy, margin) \
            if False else _resolve_net_player(x, y, vx, vy, margin)
    s = _net_sign_at(x, y)
    if s is not None:
        r = PUCK_RADIUS_FT
        y = min(NET_HALF_WIDTH_FT - r, max(-(NET_HALF_WIDTH_FT - r), y))
        u = min(GOAL_X_FT + NET_DEPTH_FT - r,
                max(GOAL_X_FT + r if not exit_ok else GOAL_X_FT - 1.0,
                    s * x))
        return s * u, y, vx, vy, True
    return x, y, vx, vy, False


def _resolve_net_player(x, y, vx, vy, margin):
    for s in (1.0, -1.0):
        u = s * x
        if GOAL_X_FT - margin < u < GOAL_X_FT + NET_DEPTH_FT + margin \
                and abs(y) < NET_HALF_WIDTH_FT + margin:
            # Push out the shallowest face, preferring the front.
            faces = ((u - (GOAL_X_FT - margin), -1.0, 0.0),
                     ((GOAL_X_FT + NET_DEPTH_FT + margin) - u, 1.0, 0.0),
                     (y + NET_HALF_WIDTH_FT + margin, 0.0, -1.0),
                     (NET_HALF_WIDTH_FT + margin - y, 0.0, 1.0))
            pen, nu, ny = min(faces)
            u, y = u + nu * pen, y + ny * pen
            vu = s * vx
            vn = vu * nu + vy * ny
            if vn < 0.0:
                vu, vy = vu - vn * nu, vy - vn * ny
            return s * u, y, s * vu, vy, True
    return x, y, vx, vy, False



def _attack_dir(side):
    """+1 if the side attacks +x (home), -1 for away."""
    return 1.0 if side == "home" else -1.0


def _net_x(side, attacking=True):
    d = _attack_dir(side)
    return GOAL_X_FT * d if attacking else -GOAL_X_FT * d


def _bench_gate(side, slot=0):
    """Where line changes enter/leave: center-ice boards, own bench side."""
    y = -HALF_WIDTH_FT + 2.0 if side == "home" else HALF_WIDTH_FT - 2.0
    return (-8.0 + 4.0 * (slot % 5), y)


def _penalty_box_gate(side):
    y = HALF_WIDTH_FT - 2.0 if side == "home" else -HALF_WIDTH_FT + 2.0
    return (6.0 if side == "home" else -6.0, y)


def _stable_unit(*parts):
    """Deterministic pseudo-random in [0, 1) from stable parts (no random)."""
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:8], "big") / float(1 << 64)


def _stable_sign(*parts):
    return 1.0 if _stable_unit(*parts) < 0.5 else -1.0


# ---------------------------------------------------------------------------
# Corrupt-input sanitization (Slice C/D fixes)
#
# Replay files and MP host streams are untrusted: feed() must never raise
# and never let one bad payload make duration/scrub unbounded.  Every
# value that reaches a handler is coerced here to a finite, bounded,
# hashable form, or dropped (None / missing) so the event degrades to
# cue-only instead of crashing the viewer.
# ---------------------------------------------------------------------------
MAX_EVENT_T = 20000.0       # >13 OT periods; beyond this is corrupt
MAX_EVENTS = 50000          # a real game emits ~2-3k PBP events
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _safe_float(value, default=None, lo=None, hi=None):
    """Finite float from int/float/numeric-string, else default; clamped."""
    if isinstance(value, bool) or value is None:
        return default
    try:
        out = float(value.strip()) if isinstance(value, str) \
            else float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(out):
        return default
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def _safe_int(value, default=None, lo=None, hi=None):
    out = _safe_float(value, default=None)
    if out is None:
        return default
    out = int(out)
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def _safe_pid(value):
    """Hashable player id: digit strings (plain-JSON replay) -> int,
    integral floats -> int, other strings kept, unhashable -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and \
            value == int(value) else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return text[:64]
    return None


def _safe_pair(value):
    """(x, y) sim-coord pair of finite floats, bounded, else None."""
    if isinstance(value, (str, bytes, dict)) or value is None:
        return None
    try:
        items = list(value)
    except TypeError:
        return None
    if len(items) < 2:
        return None
    x = _safe_float(items[0], lo=-60.0, hi=260.0)
    y = _safe_float(items[1], lo=-60.0, hi=145.0)
    if x is None or y is None:
        return None
    return (x, y)


_SPOT_KEYS = ("puck", "receiver_pos", "passer_pos", "shooter_pos",
              "puck_spot", "rebound_pos", "goalie_pos")


def _mirror_ends(data):
    """Turn an event round, in place.

    The board always shows the home club attacking to the right. The engine
    for watched games changes ends every period, as real clubs do, and says
    so on each event."""
    def turned(spot):
        return None if spot is None else (200.0 - spot[0], 85.0 - spot[1])
    for key in _SPOT_KEYS:
        if key in data:
            data[key] = turned(data[key])
    if data.get("positions"):
        data["positions"] = {pid: turned(spot)
                             for pid, spot in data["positions"].items()}
    for key, far in (("faceoff_x", 200.0), ("faceoff_y", 85.0)):
        if data.get(key) is not None:
            data[key] = far - data[key]
    data["attack_dir_home"] = 1.0


def _safe_period(value):
    if isinstance(value, str):
        text = value.strip().upper()
        if text in ("OT", "OVERTIME"):
            return 4
        if text in ("SO", "SHOOTOUT"):
            return 5
    return _safe_int(value, default=None, lo=1, hi=20)


def _safe_clock(value):
    """Seconds remaining; accepts numeric or 'MM:SS' strings."""
    if isinstance(value, str) and ":" in value:
        parts = value.strip().split(":")
        if len(parts) == 2:
            mins = _safe_float(parts[0])
            secs = _safe_float(parts[1])
            if mins is not None and secs is not None:
                return max(0.0, min(1200.0, mins * 60.0 + secs))
        return None
    return _safe_float(value, default=None, lo=0.0, hi=1200.0)


def _safe_minutes(value):
    if isinstance(value, str):
        word = _WORD_NUMBERS.get(value.strip().lower())
        if word is not None:
            return float(word)
    return _safe_float(value, default=None, lo=0.0, hi=30.0)


def _safe_str(value, limit=500):
    if value is None:
        return None
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, (int, float, bool)):
        return str(value)[:limit]
    name = getattr(value, "team_name", None) or getattr(value, "name", None)
    return str(name)[:limit] if name else None


def _fingerprint(etype, t, data):
    """Content identity of an event (arrival-order independent)."""
    def canon(v):
        if isinstance(v, dict):
            return tuple(sorted((str(k), canon(val))
                                for k, val in v.items()))
        if isinstance(v, (list, tuple)):
            return tuple(canon(x) for x in v)
        if isinstance(v, float):
            return round(v, 6)
        return v
    return hashlib.sha256(
        repr((etype, round(float(t), 6), canon(data))).encode()
    ).hexdigest()[:24]


# ---------------------------------------------------------------------------
# Roster / player identity
# ---------------------------------------------------------------------------
_ROLE_ALIASES = {
    "C": "C", "CENTER": "C", "CENTRE": "C",
    "LW": "LW", "LEFT_WING": "LW", "LEFTWING": "LW",
    "RW": "RW", "RIGHT_WING": "RW", "RIGHTWING": "RW",
    "LD": "LD", "LEFT_DEFENSE": "LD", "LEFT_DEFENCE": "LD", "LHD": "LD",
    "RD": "RD", "RIGHT_DEFENSE": "RD", "RIGHT_DEFENCE": "RD", "RHD": "RD",
    "D": "D", "DEFENSE": "D", "DEFENCE": "D", "DEFENSEMAN": "D",
    "G": "G", "GOALIE": "G", "GOALTENDER": "G",
    "F": "F", "FORWARD": "F", "XF": "XF", "W": "W", "WING": "W",
}
_FORWARD_ROLES = ("C", "LW", "RW", "F", "W", "XF")
_DEFENSE_ROLES = ("LD", "RD", "D")


def _norm_role(value, default=None):
    if value is None:
        return default
    name = getattr(value, "name", None) or getattr(value, "value", None) or value
    return _ROLE_ALIASES.get(str(name).strip().upper(), default)


@dataclass
class PlayerInfo:
    pid: object
    side: str = None            # "home" / "away" / None if not yet known
    role: str = None            # C/LW/RW/LD/RD/D/G/F/XF
    name: str = ""
    number: object = None
    archetype: str = ""         # Sniper / Power Forward / ... (style)
    style: object = None        # player_archetypes.style_profile dict


@dataclass(frozen=True)
class Moment:
    seq: int
    t: float
    type: str
    label: str
    side: str = None


@dataclass(frozen=True)
class Cue:
    """A transient presentation cue (banner/FX) active at frame time."""
    kind: str
    t: float
    expires: float
    side: str = None
    pid: object = None
    x: float = 0.0
    y: float = 0.0
    label: str = ""


@dataclass(frozen=True)
class PlayerFrame:
    pid: object
    side: str
    role: str
    name: str
    number: object
    x: float
    y: float
    vx: float
    vy: float
    heading: float              # radians, atan2(vy, vx) / facing when stopped
    speed: float                # ft per game-second
    target_x: float
    target_y: float
    on_ice: bool
    state: str                  # skating/carrier/goalie/changing_on/...
    job: str = ""


@dataclass(frozen=True)
class PuckFrame:
    x: float
    y: float
    vx: float
    vy: float
    mode: str                   # carrier/flight/loose/dead/faceoff
    carrier_id: object = None   # set only when actually on a stick
    flight_kind: str = ""       # pass/shot/rebound/deflect/settle/scatter
    z: float = 0.0              # height above ice, ft (crossbar = 4)
    vz: float = 0.0


@dataclass(frozen=True)
class Frame:
    t: float
    period: int
    clock_remaining: float
    home_score: int
    away_score: int
    players: tuple              # tuple[PlayerFrame], on-ice + departing/box
    puck: PuckFrame
    carrier_id: object          # authoritative possession player (may be
                                # in transit to him: see puck.mode)
    possession_side: str        # "home"/"away"/None
    on_ice_home: tuple          # skater pids, authoritative unit
    on_ice_away: tuple
    goalie_home: object
    goalie_away: object
    goalie_pulled_home: bool
    goalie_pulled_away: bool
    phases: tuple               # (("home", phase), ("away", phase))
    cues: tuple                 # tuple[Cue] active now
    last_event_type: str = ""
    last_event_seq: int = -1

    def player(self, pid):
        for p in self.players:
            if p.pid == pid:
                return p
        return None

    def to_dict(self):
        return {
            "t": round(self.t, 6), "period": self.period,
            "clock_remaining": round(self.clock_remaining, 6),
            "home_score": self.home_score, "away_score": self.away_score,
            "carrier_id": self.carrier_id,
            "possession_side": self.possession_side,
            "on_ice_home": list(self.on_ice_home),
            "on_ice_away": list(self.on_ice_away),
            "goalie_home": self.goalie_home, "goalie_away": self.goalie_away,
            "goalie_pulled_home": self.goalie_pulled_home,
            "goalie_pulled_away": self.goalie_pulled_away,
            "phases": dict(self.phases),
            "puck": {"x": round(self.puck.x, 6), "y": round(self.puck.y, 6),
                     "vx": round(self.puck.vx, 6), "vy": round(self.puck.vy, 6),
                     "z": round(self.puck.z, 6), "vz": round(self.puck.vz, 6),
                     "mode": self.puck.mode, "carrier_id": self.puck.carrier_id,
                     "flight_kind": self.puck.flight_kind},
            "players": [
                {"pid": p.pid, "side": p.side, "role": p.role, "name": p.name,
                 "number": p.number, "x": round(p.x, 6), "y": round(p.y, 6),
                 "vx": round(p.vx, 6), "vy": round(p.vy, 6),
                 "heading": round(p.heading, 6), "speed": round(p.speed, 6),
                 "target_x": round(p.target_x, 6),
                 "target_y": round(p.target_y, 6), "on_ice": p.on_ice,
                 "state": p.state, "job": p.job}
                for p in self.players],
            "cues": [{"kind": c.kind, "t": round(c.t, 6), "side": c.side,
                      "pid": c.pid, "x": round(c.x, 6), "y": round(c.y, 6),
                      "label": c.label} for c in self.cues],
            "last_event_type": self.last_event_type,
            "last_event_seq": self.last_event_seq,
        }


# ---------------------------------------------------------------------------
# Formation slots (center-origin feet)
# ---------------------------------------------------------------------------
# Slots are designed in attack-relative coordinates (u, y): u runs along
# the unit's attacking direction (own net u=-89, own blue line u=-25,
# red line u=0, far blue line u=+25, far net u=+89) and y is rink y.
# x = d * u with d = +1 home / -1 away.  Facing the attack direction,
# the left side (LW/LD) is y>0 for home and y<0 for away, so the left
# lane sign is d and the right lane sign is -d; *_left slots always sit
# on the LW/LD side and *_right slots on the RW/RD side.
#
# Every system returns puck-aware slots: strong side follows the puck,
# layers compress/extend with puck depth, the strong-side D pinches
# only when the puck is low on his wall, and weak-side slots hold their
# lane instead of collapsing across the middle.  Final slots are
# spacing-separated (>= ~8.5 ft), pushed out of both nets/creases
# (net-front slots sit in front of the crease, never in it) and clamped
# to the boards with margin >= 2 ft.
_FORMATION_SYSTEMS = (
    "breakout", "pp_breakout", "neutral_122", "neutral_113", "rush",
    "backcheck", "forecheck_212", "forecheck_122", "forecheck_14",
    "dz_coverage", "oz_spread", "pp_umbrella", "pp_131",
    "extra_attacker", "pk_box", "pk_diamond",
)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _separate_slots(slots, min_dist=8.5):
    """Deterministically push slots apart to a minimum spacing.

    Anchor slots (pressure man, retriever, net-front, QB) move least so
    puck pressure / net presence survives separation."""
    anchors = ("f1", "d_retriever", "net_front", "qb", "pk_low")
    names = list(slots)
    pts = {k: [float(v[0]), float(v[1])] for k, v in slots.items()}
    for _ in range(40):
        moved = False
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                dx, dy = pts[b][0] - pts[a][0], pts[b][1] - pts[a][1]
                dist = math.hypot(dx, dy)
                if dist >= min_dist:
                    continue
                if dist < 1e-6:
                    dx, dy, dist = 1.0, 0.35, math.hypot(1.0, 0.35)
                push = (min_dist - dist) / dist
                wa = 0.25 if a.startswith(anchors) else 0.5
                wb = 0.25 if b.startswith(anchors) else 0.5
                tot = wa + wb
                pts[a][0] -= dx * push * wa / tot
                pts[a][1] -= dy * push * wa / tot
                pts[b][0] += dx * push * wb / tot
                pts[b][1] += dy * push * wb / tot
                moved = True
        if not moved:
            break
    return {k: (v[0], v[1]) for k, v in pts.items()}


def _avoid_nets(name, x, y):
    """Keep a slot out of both net frames and creases.

    Net-front slots are exempt from the crease push only in the sense
    that they are designed in front of it; nothing may sit inside the
    net rectangle (behind the goal line, between the posts)."""
    for net_x in (-GOAL_X_FT, GOAL_X_FT):
        front = 1.0 if net_x < 0 else -1.0   # toward center ice
        # Inside the net frame: behind the line, between/near the posts.
        if (x - net_x) * front < 1.0 and abs(x - net_x) < 5.0 \
                and abs(y) < 5.5:
            y = 5.5 if y >= 0 else -5.5
        # Crease: 6 ft semicircle in front of the net; keep skaters on
        # or outside its edge (net-front screens at ~11-13 ft out).
        if (x - net_x) * front > 0:
            dist = math.hypot(x - net_x, y)
            if 1e-6 < dist < 7.5:
                s = 7.5 / dist
                x, y = net_x + (x - net_x) * s, y * s
    return x, y


def formation_slots(system, side, puck=(0.0, 0.0), count=5):
    """Named formation slots for one unit.

    system: "breakout"/"pp_breakout", "neutral_122" (alias "neutral"),
    "neutral_113", "rush", "backcheck", "forecheck_212"/"_122"/"_14",
    "dz_coverage", "oz_spread", "pp_umbrella", "pp_131",
    "extra_attacker" (6v5), "pk_box", "pk_diamond".
    Returns {slot_name: (x, y)} sized for `count` skaters (3..6), with
    the subset for short units chosen to keep the shape recognizable
    (e.g. 4-man breakout keeps both D, the C swing and the strong wing;
    3-man PK is a triangle, 4-man PK diamond is high/mid/mid/low)."""
    d = _attack_dir(side)
    try:
        px = _safe_float(puck[0], default=0.0, lo=-130.0, hi=130.0)
        py = _safe_float(puck[1], default=0.0, lo=-70.0, hi=70.0)
    except (TypeError, IndexError, KeyError):
        px = py = 0.0
    pu = d * px                              # puck u (attack-relative)
    strong = 1.0 if py > 0 else -1.0 if py < 0 else d
    left, right = d, -d                      # LW/LD lane, RW/RD lane
    system = str(system or "neutral_122").lower().replace("-", "").replace(
        " ", "_")
    aliases = {
        "neutral": "neutral_122", "trap": "neutral_122",
        "neutral122": "neutral_122", "trap_122": "neutral_122",
        "neutral113": "neutral_113", "trap_113": "neutral_113",
        "umbrella": "pp_umbrella", "pp_setup": "pp_umbrella",
        "power_play": "pp_umbrella", "pp131": "pp_131",
        "pp_1_3_1": "pp_131", "6v5": "extra_attacker",
        "extra": "extra_attacker", "box": "pk_box",
        "pk_coverage": "pk_box", "penalty_kill": "pk_box",
        "diamond": "pk_diamond", "forecheck": "forecheck_212",
        "pk_forecheck": "forecheck_122", "forecheck212": "forecheck_212",
        "forecheck122": "forecheck_122", "forecheck14": "forecheck_14",
        "dzone": "dz_coverage", "defense": "dz_coverage",
        "oz_attack": "oz_spread", "attack": "oz_spread",
        "neutral_attack": "rush", "transition": "rush",
    }
    system = aliases.get(system, system)
    if system not in _FORMATION_SYSTEMS:
        system = "neutral_122"
    count = _safe_int(count, default=5, lo=1, hi=6)

    # D pair at the far blue line for forechecks: hold the line with a
    # gap, pinch down the strong wall ONLY when the puck is low on that
    # wall (below the dots, outside the hashmarks) and F3 is high.
    def forecheck_d(pinch_u):
        base_u = _clamp(pu - 44.0, 26.0, 30.0)
        pinch = pu >= pinch_u and abs(py) >= 14.0
        dl = (46.0, strong * 29.0) if pinch and strong == left \
            else (base_u, left * 11.0)
        dr = (46.0, strong * 29.0) if pinch and strong == right \
            else (base_u, right * 11.0)
        return dl, dr

    # F1 angle: defensive side of the carrier, inside shoulder, forcing
    # him to the boards (never straight at the puck from the middle).
    f1_angle = (_clamp(pu - 2.0, 28.0, 92.0),
                _clamp(py - strong * 5.0, -34.0, 34.0))

    if system in ("breakout", "pp_breakout"):
        # Retriever behind the net on the puck side, partner net-front
        # on the weak post, C low swing under the dots, strong wing on
        # the boards at the hashmarks, weak wing stretching the far
        # lane.  PP breakout stretches the weak wing to the red line.
        stretch_u = -27.0 if system == "pp_breakout" else -36.0
        slots = {
            "d_retriever": (_clamp(pu - 13.0, -96.0, -90.0),
                            strong * _clamp(abs(py) * 0.7, 7.0, 18.0)),
            "d_partner": (-78.0, -strong * 5.0),
            "c_support": (-69.0, strong * 11.0),
            "wing_strong": (-54.0, strong * 33.0),
            "wing_weak": (stretch_u, -strong * 25.0),
            "extra": (-47.0, -strong * 6.0),
        }
        order = ["d_retriever", "d_partner", "c_support", "wing_strong",
                 "wing_weak", "extra"]
        subsets = {3: ["d_retriever", "c_support", "wing_strong"],
                   4: order[:4]}
    elif system == "neutral_122":
        # 1-2-2 trap: F1 angles at the red line, two forwards stand up
        # in the lanes at the blue line, D pair gaps behind them.
        layer_u = _clamp(pu - 22.0, -20.0, 2.0)
        slots = {
            "f1": (_clamp(pu - 5.0, -2.0, 20.0),
                   _clamp(py * 0.6 - strong * 3.0, -22.0, 22.0)),
            "f2": (layer_u, strong * 17.0),
            "lane_weak": (layer_u, -strong * 17.0),
            "d_left": (-34.0, left * 10.0),
            "d_right": (-34.0, right * 10.0),
            "extra": (-13.0, -strong * 4.0),
        }
        if count == 4:      # 1-1-2: middle forward takes the weak lane
            slots["f2"] = (layer_u, -strong * 8.0)
        order = ["f1", "f2", "lane_weak", "d_left", "d_right", "extra"]
        subsets = {3: ["f1", "d_left", "d_right"],
                   4: ["f1", "f2", "d_left", "d_right"]}
    elif system == "neutral_113":
        # 1-1-3: F1 angles, F2 locks the middle, three across the blue
        # line (weak wing + D pair; strong wing is the 6th man).
        slots = {
            "f1": (_clamp(pu - 5.0, 0.0, 22.0),
                   _clamp(py * 0.6 - strong * 3.0, -22.0, 22.0)),
            "f2": (_clamp(pu - 24.0, -16.0, 0.0), -strong * 7.0),
            "lane_weak": (-24.0, -strong * 25.0),
            "d_left": (-31.0, left * 11.0),
            "d_right": (-31.0, right * 11.0),
            "extra": (-24.0, strong * 25.0),
        }
        order = ["f1", "f2", "lane_weak", "d_left", "d_right", "extra"]
        subsets = {3: ["f1", "d_left", "d_right"],
                   4: ["f1", "f2", "d_left", "d_right"]}
    elif system == "rush":
        # Attacking through neutral: wings hold wide lanes level with
        # the puck, C supports underneath, D trail as the triangle apex.
        slots = {
            "c_support": (_clamp(pu - 9.0, -42.0, 55.0),
                          _clamp(py * 0.35, -10.0, 10.0)),
            "wing_left": (_clamp(pu + 4.0, -30.0, 68.0), left * 26.0),
            "wing_right": (_clamp(pu + 4.0, -30.0, 68.0), right * 26.0),
            "d_left": (_clamp(pu - 30.0, -70.0, 30.0), left * 12.0),
            "d_right": (_clamp(pu - 30.0, -70.0, 30.0), right * 12.0),
            "extra": (_clamp(pu - 16.0, -50.0, 50.0), -strong * 14.0),
        }
        order = ["c_support", "wing_left", "wing_right", "d_left",
                 "d_right", "extra"]
        subsets = {3: ["c_support", "wing_left", "wing_right"],
                   4: ["wing_left", "wing_right", "d_left", "d_right"]}
    elif system == "backcheck":
        # Possession flipped / rush coming: C backchecks through the
        # middle to the slot, wings take outside lanes to the points,
        # D pair holds a gap in front of the carrier.  Forwards start
        # behind the puck (u > pu), D in front of it (u < pu).
        slots = {
            "bc_middle": (_clamp(pu + 11.0, -18.0, 45.0),
                          _clamp(py * 0.3, -8.0, 8.0)),
            "bc_left": (_clamp(pu + 16.0, -14.0, 50.0), left * 19.0),
            "bc_right": (_clamp(pu + 16.0, -14.0, 50.0), right * 19.0),
            "d_left": (_clamp(pu - 15.0, -60.0, -32.0), left * 9.0),
            "d_right": (_clamp(pu - 15.0, -60.0, -32.0), right * 9.0),
            "extra": (_clamp(pu + 20.0, -10.0, 55.0), -strong * 10.0),
        }
        order = ["bc_middle", "bc_left", "bc_right", "d_left", "d_right",
                 "extra"]
        subsets = {3: ["bc_middle", "d_left", "d_right"],
                   4: ["bc_middle", "bc_left", "d_left", "d_right"]}
    elif system == "forecheck_212":
        # F1 angles inside-out, F2 seals the strong wall outlet, F3
        # high in the slot on the weak lane, D at the blue line.
        dl, dr = forecheck_d(pinch_u=70.0)
        slots = {
            "f1": f1_angle,
            "f2": (_clamp(pu - 13.0, 34.0, 86.0), strong * 28.0),
            "f3": (_clamp(pu - 24.0, 38.0, 68.0), -strong * 7.0),
            "d_left": dl, "d_right": dr,
            "extra": (_clamp(pu - 18.0, 40.0, 74.0), -strong * 20.0),
        }
        order = ["f1", "f2", "f3", "d_left", "d_right", "extra"]
        subsets = {3: ["f1", "f3", "d_left"],
                   4: ["f1", "f3", "d_left", "d_right"]}
    elif system == "forecheck_122":
        # F1 angles, F2/F3 lock both wall lanes, D hold the line
        # (pinch only when the puck is buried low on the strong wall).
        dl, dr = forecheck_d(pinch_u=76.0)
        lane_u = _clamp(pu - 20.0, 36.0, 64.0)
        slots = {
            "f1": f1_angle,
            "f2": (lane_u, strong * 19.0),
            "lane_weak": (lane_u, -strong * 19.0),
            "d_left": dl, "d_right": dr,
            "extra": (_clamp(pu - 28.0, 34.0, 56.0), 0.0),
        }
        order = ["f1", "f2", "lane_weak", "d_left", "d_right", "extra"]
        subsets = {3: ["f1", "f2", "d_left"],
                   4: ["f1", "f2", "d_left", "d_right"]}
    elif system == "forecheck_14":
        # 1-4: lone F1 angles, four across behind him (two forwards in
        # the lanes, D pair gapping at the blue line).
        layer_u = _clamp(pu - 26.0, 18.0, 52.0)
        d_u = min(_clamp(pu - 46.0, 16.0, 28.0), layer_u - 12.0)
        slots = {
            "f1": (_clamp(pu - 4.0, 28.0, 90.0),
                   _clamp(py - strong * 6.0, -34.0, 34.0)),
            "f2": (layer_u, strong * 18.0),
            "lane_weak": (layer_u, -strong * 18.0),
            "d_left": (d_u, left * 11.0),
            "d_right": (d_u, right * 11.0),
            "extra": (_clamp(pu - 34.0, 14.0, 44.0), 0.0),
        }
        order = ["f1", "f2", "lane_weak", "d_left", "d_right", "extra"]
        subsets = {3: ["f1", "d_left", "d_right"],
                   4: ["f1", "f2", "d_left", "d_right"]}
    elif system == "dz_coverage":
        # Strong D to the corner when the puck is low (net-front strong
        # post when it is high), partner net-front on the weak post, C
        # low support in the slot, strong wing to the point, weak wing
        # collapses to the backdoor.  Weak point is conceded at 5v5.
        if pu < -62.0:
            d_strong = (_clamp(pu - 4.0, -86.0, -74.0),
                        strong * _clamp(abs(py) * 0.85, 14.0, 30.0))
        else:
            d_strong = (-78.0, strong * 7.0)
        slots = {
            "d_strong": d_strong,
            "d_net": (-77.0, -strong * 6.0),
            "c_support": (_clamp(pu + 10.0, -72.0, -60.0), strong * 11.0),
            "point_strong": (-56.0, strong * 21.0),
            "backdoor": (-70.0, -strong * 15.0),
            "extra": (-56.0, -strong * 21.0),
        }
        order = ["d_strong", "d_net", "c_support", "point_strong",
                 "backdoor", "extra"]
        subsets = {3: ["d_strong", "d_net", "c_support"],
                   4: ["d_strong", "d_net", "c_support", "backdoor"]}
    elif system == "oz_spread":
        # Puck low: cycle triangle (strong wing low on the wall, slot
        # man, strong point pinched down) with weak wing at the
        # backdoor.  Puck high: spread to the circles, points walk
        # the line.
        if pu > 68.0:
            wing_strong = (_clamp(pu + 6.0, 74.0, 92.0), strong * 27.0)
            slot = (63.0, strong * 5.0)
            wing_weak = (76.0, -strong * 15.0)
            p_strong, p_weak = (40.0, strong * 24.0), (32.0, -strong * 13.0)
        else:
            wing_strong = (58.0, strong * 24.0)
            slot = (64.0, _clamp(py * 0.2, -6.0, 6.0))
            wing_weak = (72.0, -strong * 17.0)
            p_strong, p_weak = (34.0, strong * 13.0), (34.0, -strong * 13.0)
        slots = {
            "slot": slot,
            "wing_strong": wing_strong,
            "wing_weak": wing_weak,
            "point_left": p_strong if strong == left else p_weak,
            "point_right": p_strong if strong == right else p_weak,
            "extra": (77.0, -strong * 4.0),
        }
        order = ["slot", "wing_strong", "wing_weak", "point_left",
                 "point_right", "extra"]
        subsets = {3: ["slot", "wing_strong", "point_left"],
                   4: ["slot", "wing_strong", "point_left", "point_right"]}
    elif system in ("pp_umbrella", "pp_131", "extra_attacker"):
        tilt = _clamp(py * 0.22, -8.0, 8.0)
        if system == "pp_umbrella":
            slots = {
                "qb": (35.0, tilt),
                "flank_left": (54.0, left * 21.0),
                "flank_right": (54.0, right * 21.0),
                "bumper": (62.0, _clamp(py * 0.12, -4.0, 4.0)),
                "net_front": (77.0, strong * 3.0),
                "extra": (70.0, -strong * 13.0),
            }
        elif system == "pp_131":
            # 1-3-1: QB top, flanks at the circles (weak flank is the
            # one-timer), bumper in the slot, net-front weak post.
            slots = {
                "qb": (35.0, tilt),
                "flank_left": (58.0, left * 22.0),
                "flank_right": (58.0, right * 22.0),
                "bumper": (64.0, strong * 2.0),
                "net_front": (78.0, -strong * 3.0),
                "extra": (71.0, strong * 14.0),
            }
        else:
            # 6v5 extra attacker: 1-3-1 plus a second net presence on
            # the weak post.
            slots = {
                "qb": (36.0, tilt),
                "flank_left": (56.0, left * 21.0),
                "flank_right": (56.0, right * 21.0),
                "bumper": (65.0, 0.0),
                "net_front": (78.0, strong * 4.0),
                "extra": (74.0, -strong * 10.0),
            }
        order = ["qb", "flank_left", "flank_right", "bumper",
                 "net_front", "extra"]
        subsets = {3: ["qb", "flank_left", "flank_right"],
                   4: ["qb", "flank_left", "flank_right", "net_front"]}
    elif system == "pk_box":
        # Box collapses toward the puck; strong high forward pressures
        # the point only when the puck is high, low pair owns the
        # net-front / backdoor posts.
        tilt = _clamp(py * 0.18, -6.0, 6.0)
        high_strong = (-52.0, strong * 17.0) if pu > -52.0 \
            else (-59.0, strong * 11.0 + tilt)
        high_weak = (-59.0, -strong * 11.0 + tilt)
        slots = {
            "pk_high_left": high_strong if strong == left else high_weak,
            "pk_high_right": high_strong if strong == right else high_weak,
            "pk_low_left": (-77.0, left * 6.5),
            "pk_low_right": (-77.0, right * 6.5),
            "pk_extra": (-68.0, -strong * 2.0),
            "pk_extra2": (-50.0, strong * 4.0),
        }
        if count <= 3:      # 5v3 triangle
            slots = {
                "pk_high": (-61.0, tilt),
                "pk_low_left": (-77.0, left * 6.5),
                "pk_low_right": (-77.0, right * 6.5),
            }
            order = list(slots)
            subsets = {}
        else:
            order = ["pk_high_left", "pk_high_right", "pk_low_left",
                     "pk_low_right", "pk_extra", "pk_extra2"]
            subsets = {}
    else:  # pk_diamond
        # Diamond vs a point-heavy PP: high forward pressures the QB,
        # mid pair takes the flanks, low D owns the net-front.  At
        # three killers it collapses to a tight triangle.
        if count <= 3:
            slots = {
                "pk_high": (-60.0, _clamp(py * 0.3, -10.0, 10.0)),
                "pk_low_left": (-77.0, left * 6.5),
                "pk_low_right": (-77.0, right * 6.5),
            }
            order = list(slots)
            subsets = {}
        else:
            slots = {
                "pk_high": (_clamp(pu + 12.0, -52.0, -38.0),
                            _clamp(py * 0.55, -20.0, 20.0)),
                "pk_mid_left": (-66.0, left * 15.0),
                "pk_mid_right": (-66.0, right * 15.0),
                "pk_low": (-78.0, -strong * 2.0),
                "pk_extra": (-71.0, strong * 8.0),
                "pk_extra2": (-60.0, -strong * 6.0),
            }
            order = ["pk_high", "pk_mid_left", "pk_mid_right", "pk_low",
                     "pk_extra", "pk_extra2"]
            subsets = {}

    names = subsets.get(count) or order[:count]
    picked = {k: (d * slots[k][0], slots[k][1]) for k in names}
    picked = _separate_slots(picked)
    out = {}
    for name, (x, y) in picked.items():
        x, y = _avoid_nets(name, x, y)
        out[name] = clamp_boards(x, y, margin=2.0)
    # Separation can be undone by clamping in a corner; one more pass
    # in rink space, then re-clamp (slots are designed spaced, so this
    # is a safety net for extreme puck positions, not the shape).
    out = _separate_slots(out)
    return {k: clamp_boards(*_avoid_nets(k, x, y), margin=2.0)
            for k, (x, y) in out.items()}


# Slot -> preferred role class.  Graded penalties (not hard bans) so a
# 4-forward PP unit can still put a forward at QB and a second D can
# take the bumper/net-front, while D-to-point/net and C-to-middle stay
# strongly preferred.  Side penalties keep LW/LD on the left lane and
# RW/RD on the right lane (left = +y home, -y away).
_SLOT_CLASS = (
    (("qb", "point_left", "point_right", "d_left", "d_right",
      "d_retriever", "d_partner", "d_strong", "d_net", "pk_low"), "D"),
    (("bumper", "slot", "c_support", "low_support", "bc_middle",
      "pk_high", "f3"), "C"),
    (("flank", "wing", "f1", "f2", "lane_weak", "backdoor", "point_strong",
      "net_front", "bc_left", "bc_right", "pk_mid", "extra",
      "pk_extra"), "W"),
)
_CLASS_PENALTY = {
    # (slot class, player class) -> penalty
    ("D", "D"): 0.0, ("D", "C"): 26.0, ("D", "W"): 34.0, ("D", "F"): 30.0,
    ("C", "C"): 0.0, ("C", "W"): 16.0, ("C", "F"): 8.0, ("C", "D"): 42.0,
    ("W", "W"): 0.0, ("W", "C"): 12.0, ("W", "F"): 6.0, ("W", "D"): 55.0,
}
# D-friendly forward slots (D at the bumper / net-front is a real look).
_SLOT_D_PENALTY = {"bumper": 30.0, "net_front": 38.0, "extra": 42.0,
                   "slot": 36.0, "backdoor": 48.0,
                   # Diamond mids are a normal D spot on a 2F2D kill;
                   # without this the optimizer strands a D at pk_high.
                   "pk_mid_left": 30.0, "pk_mid_right": 30.0}


def _player_class(role):
    if role in _DEFENSE_ROLES:
        return "D"
    if role == "C":
        return "C"
    if role in ("LW", "RW"):
        return "W"
    if role == "G":
        return "G"
    return "F"


def _slot_role_penalty(slot, role, slot_pos=None, side="home"):
    """Role/side fit penalty for assigning `role` to `slot`.

    slot_pos/side enable lane discipline: a left-side player (LW/LD)
    pays for a right-lane slot and vice versa, including strong/weak
    slots whose lane depends on the puck side."""
    if role == "G":
        return 500.0
    cls = None
    for prefixes, klass in _SLOT_CLASS:
        if slot.startswith(prefixes):
            cls = klass
            break
    if cls is None:
        cls = "F"
    pcls = _player_class(role)
    if pcls == "D" and slot in _SLOT_D_PENALTY:
        penalty = _SLOT_D_PENALTY[slot]
    elif cls == "F":
        penalty = 4.0
    else:
        penalty = _CLASS_PENALTY.get((cls, pcls), 20.0)
    # Lane discipline.
    d = _attack_dir(side)
    natural = None
    if role in ("LW", "LD"):
        natural = d
    elif role in ("RW", "RD"):
        natural = -d
    if natural is not None:
        if slot.endswith("_left"):
            penalty += 0.0 if natural == d else 16.0
        elif slot.endswith("_right"):
            penalty += 0.0 if natural == -d else 16.0
        elif slot_pos is not None and abs(slot_pos[1]) >= 9.0:
            # Strong/weak/board lane: prefer the player's own side.
            if (slot_pos[1] > 0) != (natural > 0):
                penalty += 10.0
    return penalty


# Archetype slot fit (negative = wants the job): PF/grinder net-front,
# sniper flank/bumper, playmaker half-boards/QB, grinder F1, two-way
# safety/PK-high, OFD/PMD point+retriever, shutdown D net/PK-low.
_ARCH_SLOT_FIT = (
    (("net_front",), {"Power Forward": -34, "Grinder": -20,
                      "Enforcer": -24, "Sniper": 14, "Playmaker": 27,
                      "Offensive Defenseman": 34,
                      "Puck-Moving Defenseman": 34,
                      "Defensive Defenseman": 10,
                      "Physical Defenseman": -7}),
    (("bumper", "slot"), {"Sniper": -24, "Power Forward": -14,
                          "Playmaker": -10, "Two-Way Forward": -7,
                          "Grinder": 10, "Enforcer": 14}),
    (("flank",), {"Sniper": -20, "Playmaker": -17, "Power Forward": -7,
                  "Grinder": 14, "Enforcer": 20}),
    (("qb", "point_left", "point_right"),
     {"Offensive Defenseman": -27, "Puck-Moving Defenseman": -24,
      "Playmaker": -14, "Two-Way Defenseman": -7,
      "Defensive Defenseman": 24, "Physical Defenseman": 17}),
    (("f1",), {"Grinder": -27, "Power Forward": -17, "Enforcer": -14,
               "Two-Way Forward": -10, "Sniper": 20, "Playmaker": 17}),
    (("f2",), {"Grinder": -14, "Power Forward": -10,
               "Two-Way Forward": -10, "Sniper": 10}),
    (("f3", "bc_middle", "pk_high"),
     {"Two-Way Forward": -20, "Grinder": -14, "Sniper": 14,
      "Playmaker": 7}),
    (("d_retriever",), {"Puck-Moving Defenseman": -27,
                        "Offensive Defenseman": -20,
                        "Defensive Defenseman": 20,
                        "Physical Defenseman": 17}),
    (("d_partner", "d_net", "pk_low"),
     {"Defensive Defenseman": -20, "Physical Defenseman": -17,
      "Two-Way Defenseman": -10, "Offensive Defenseman": 17,
      "Puck-Moving Defenseman": 14}),
    (("d_strong",),
     {"Defensive Defenseman": -14, "Physical Defenseman": -14,
      "Two-Way Defenseman": -10, "Offensive Defenseman": 7}),
    (("c_support",), {"Playmaker": -20, "Two-Way Forward": -14,
                      "Power Forward": -7, "Grinder": 7}),
    (("wing_strong",), {"Grinder": -14, "Power Forward": -10,
                        "Playmaker": -10, "Sniper": 7}),
    (("wing_weak", "backdoor"), {"Sniper": -17, "Power Forward": -10,
                                 "Grinder": 7}),
)


def _arch_slot_penalty(slot, archetype):
    if not archetype:
        return 0.0
    for prefixes, table in _ARCH_SLOT_FIT:
        if slot.startswith(prefixes):
            return float(table.get(archetype, 0.0))
    return 0.0


_PENALTY_CACHE = {}


def _slot_penalty_cached(name, role, sx, sy, side, archetype=""):
    # _slot_role_penalty depends on slot_pos only via |y|>=9 and sign(y).
    y_bucket = 0 if abs(sy) < 9.0 else (1 if sy > 0 else -1)
    key = (name, role, side, y_bucket, archetype)
    out = _PENALTY_CACHE.get(key)
    if out is None:
        out = (_slot_role_penalty(name, role, (sx, sy), side)
               + _arch_slot_penalty(name, archetype))
        if len(_PENALTY_CACHE) < 4096:
            _PENALTY_CACHE[key] = out
    return out


def assign_formation(players, slots, side="home", current=None):
    """Deterministically assign players to formation slots.

    players: iterable of (pid, role, x, y[, archetype]).  slots: {name: (x, y)}.
    Returns {pid: (slot_name, (x, y))}.  Exact minimum-cost assignment
    (units are <= 6 skaters) over role/side penalty + capped distance,
    with a small hysteresis bonus for keeping a player's current slot
    (`current`: {pid: slot_name}) so shapes do not churn on refresh.
    Ties break on (pid, slot) order: fully deterministic."""
    players = list(players)
    names = list(slots)
    if not players or not names:
        return {}
    current = current or {}
    # Cost matrix once (the DP previously recomputed every pair cost
    # on every transition -- the single hottest function in a cold
    # scrub build, Slice D2).
    costs = []
    for _pl in players:
        pid, role, x, y = _pl[:4]
        _arch = _pl[4] if len(_pl) > 4 else ""
        row = []
        for name in names:
            sx, sy = slots[name]
            c = _slot_penalty_cached(name, role, sx, sy, side, _arch)
            c += min(math.hypot(x - sx, y - sy), 45.0) * 0.7
            if current.get(pid) == name:
                c -= 5.0
            row.append(c)
        costs.append(row)

    if len(players) <= 8 and len(names) <= 8:
        by_player = len(players) <= len(names)
        n_outer = len(players) if by_player else len(names)
        n_inner = len(names) if by_player else len(players)
        # Cheapest full assignment by dynamic programming over the set of
        # slots already used.
        full = 1 << n_inner
        infinite = float("inf")
        best = [infinite] * full
        best[0] = 0.0
        parents = []
        for i in range(n_outer):
            following = [infinite] * full
            parent = [None] * full
            for mask, total in enumerate(best):
                if total == infinite:
                    continue
                free = ~mask & (full - 1)
                while free:
                    bit = free & -free
                    free ^= bit
                    j = bit.bit_length() - 1
                    pi, ni = (i, j) if by_player else (j, i)
                    cost = total + costs[pi][ni]
                    if cost < following[mask | bit] - 1e-9:
                        following[mask | bit] = cost
                        parent[mask | bit] = (mask, j)
            best = following
            parents.append(parent)
        mask = min(range(full), key=lambda m: best[m])
        choices = []
        for i in range(n_outer - 1, -1, -1):
            previous, j = parents[i][mask]
            pi, ni = (i, j) if by_player else (j, i)
            choices.append((players[pi][0], names[ni]))
            mask = previous
        return {pid: (name, slots[name]) for pid, name in reversed(choices)}
    pairs = []
    for i, player in enumerate(players):
        for j, name in enumerate(names):
            pairs.append((costs[i][j], str(player[0]), name, player[0]))
    pairs.sort(key=lambda p: (p[0], p[1], p[2]))
    out, used_p, used_s = {}, set(), set()
    for _c, _sp, name, pid in pairs:
        if pid in used_p or name in used_s:
            continue
        out[pid] = (name, slots[name])
        used_p.add(pid)
        used_s.add(name)
    return out


# ---------------------------------------------------------------------------
# Internal simulation state (presentation only)
# ---------------------------------------------------------------------------
class _Skater:
    __slots__ = ("pid", "side", "role", "x", "y", "vx", "vy", "heading",
                 "tx", "ty", "auth_x", "auth_y", "auth_t", "job", "state",
                 "state_until", "slot", "slot_x", "slot_y", "ix", "iy",
                 "ax", "ay", "stx", "sty", "idle")

    def __init__(self, pid, side, role, x, y):
        self.pid, self.side, self.role = pid, side, role
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.heading = 0.0 if side == "home" else math.pi
        self.tx, self.ty = x, y
        self.auth_x, self.auth_y, self.auth_t = x, y, -1e9
        self.job = ""
        self.state = "skating"
        self.state_until = -1e9
        self.slot = ""
        self.slot_x, self.slot_y = x, y
        self.ix = self.iy = 0.0     # decaying hit impulse (accel-capped)
        self.ax = self.ay = 0.0     # smoothed accel (jerk-limited)
        self.stx, self.sty = x, y   # smoothed steering target
        self.idle = None            # cached idle-orbit params


class _Flight:
    """One accel-capped puck flight.  Position/velocity are integrated
    (never interpolated), so retargeting only changes x1/y1/target_pid
    and cannot jump the puck.  x0/y0/t0 record the launch for reference;
    t1 is the profile-estimated arrival, deadline the give-up time."""
    __slots__ = ("kind", "x0", "y0", "x1", "y1", "t0", "t1",
                 "arrival_carrier", "rebound_side", "vx", "vy", "cap",
                 "accel", "brake", "target_pid", "goal_mouth_side",
                 "allow_out", "deadline", "retries", "bounces", "z1")

    def __init__(self, kind, x0, y0, x1, y1, t0, t1,
                 arrival_carrier=None, rebound_side=None):
        self.kind = kind
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.t0, self.t1 = t0, t1
        self.arrival_carrier = arrival_carrier
        self.rebound_side = rebound_side
        self.vx = self.vy = 0.0
        self.cap = 22.0
        self.accel = 160.0
        self.brake = 100.0        # 0 = impact flight (shot: no braking)
        self.target_pid = None    # track this skater's current position
        self.goal_mouth_side = None
        self.allow_out = False    # explicit over-glass: may leave rink
        self.deadline = t1 + 2.0
        self.retries = 0
        self.bounces = 0
        self.z1 = 0.0           # target height above ice, ft


class _State:
    __slots__ = ("t", "period", "clock", "home_score", "away_score",
                 "skaters", "on_ice", "goalie", "pulled", "penalty_box",
                 "puck_x", "puck_y", "puck_vx", "puck_vy", "puck_z", "puck_vz",
                 "puck_mode",
                 "flight", "loose_tx", "loose_ty", "carrier_id",
                 "possession_side", "phases", "cues", "pending_carrier",
                 "pending_outcome", "faceoff_release", "faceoff_dot",
                 "celebration_until", "celebration_side", "last_type",
                 "last_seq", "seen_skate", "formation_key", "dead_until",
                 "clock_t", "formation_t", "puck_off_x", "puck_off_y",
                 "pending_freeze", "cued_keys", "penalty_meta",
                 "auth_strength", "last_key", "goal_return_pending",
                 "last_goal", "formation_quick_key", "solo_until",
                 "skater_order")

    def __init__(self):
        self.t = 0.0
        self.period = 1
        self.clock = 1200.0
        self.home_score = self.away_score = 0
        self.skaters = {}                       # pid -> _Skater (all known
                                                # on-ice/departing/box)
        self.on_ice = {"home": [], "away": []}  # authoritative skater pids
        self.goalie = {"home": None, "away": None}
        self.pulled = {"home": False, "away": False}
        self.penalty_box = {}                   # pid -> expiry t
        self.puck_x = self.puck_y = 0.0
        self.puck_vx = self.puck_vy = 0.0
        self.puck_z = self.puck_vz = 0.0
        self.puck_mode = "dead"
        self.flight = None
        self.loose_tx = self.loose_ty = 0.0
        self.carrier_id = None
        self.possession_side = None
        self.phases = {"home": "", "away": ""}
        self.cues = []
        self.pending_carrier = None             # (pid, at_t)
        self.pending_outcome = None             # recorded event dict
        self.faceoff_release = -1e9
        self.faceoff_dot = (0.0, 0.0)
        self.celebration_until = -1e9
        self.celebration_side = None
        self.last_type = ""
        self.last_seq = -1
        self.seen_skate = False
        self.formation_key = None
        self.dead_until = -1e9
        self.clock_t = 0.0
        self.formation_t = -1e9
        self.puck_off_x = self.puck_off_y = 0.0   # carrier stick offset
        self.pending_freeze = None   # (goalie pid, side, key) on landing
        self.cued_keys = set()       # outcome cues already announced
        self.penalty_meta = {}       # pid -> (start_t, minutes, side)
        # Authoritative skater count per side from the last skate /
        # line-change snapshot; _ensure_on_ice may never exceed it
        # (too-many-men cap).  None until a snapshot is seen.
        self.auth_strength = {"home": None, "away": None}
        self.last_key = ""
        # Sides whose goalie was pulled when a goal was scored: he
        # returns at the ensuing faceoff even if goalie_back is lost.
        self.goal_return_pending = set()
        self.last_goal = None        # (t, side) for duplicate-goal guard
        self.formation_quick_key = None
        self.solo_until = -1e9       # shootout / penalty-shot 1v1 window
        self.skater_order = None     # cached sorted pid list

    def copy(self):
        """Fast checkpoint copy (deepcopy of ~40 slotted skaters was a
        measurable slice of cold-scrub cost).  Cues/records are frozen
        or treated immutable, so they are shared."""
        st = _State.__new__(_State)
        for name in _State.__slots__:
            setattr(st, name, getattr(self, name))
        skaters = {}
        for pid, sk in self.skaters.items():
            clone = _Skater.__new__(_Skater)
            for name in _Skater.__slots__:
                setattr(clone, name, getattr(sk, name))
            skaters[pid] = clone
        st.skaters = skaters
        st.on_ice = {s: list(v) for s, v in self.on_ice.items()}
        st.goalie = dict(self.goalie)
        st.pulled = dict(self.pulled)
        st.penalty_box = dict(self.penalty_box)
        st.penalty_meta = dict(self.penalty_meta)
        st.auth_strength = dict(self.auth_strength)
        st.phases = dict(self.phases)
        st.cues = list(self.cues)
        st.cued_keys = set(self.cued_keys)
        st.goal_return_pending = set(self.goal_return_pending)
        st.skater_order = list(self.skater_order) \
            if self.skater_order is not None else None
        if self.flight is not None:
            fl = _Flight.__new__(_Flight)
            for name in _Flight.__slots__:
                setattr(fl, name, getattr(self.flight, name))
            st.flight = fl
        return st


@dataclass
class _Recorded:
    seq: int                     # canonical index in sorted order
    t: float
    type: str
    data: dict = field(default_factory=dict)
    key: str = ""                # content fingerprint (see _fingerprint)


BIG_MOMENT_TYPES = frozenset({
    "goal", "penalty", "fight", "brawl", "penalty_shot", "shootout_attempt",
})
_OUTCOME_TYPES = frozenset({"goal", "save", "blocked_shot", "missed_shot"})
_PUCK_TOUCH_TYPES = frozenset({
    "pass", "shot", "faceoff", "goal", "save", "blocked_shot", "missed_shot",
    "battle", "penalty", "icing", "offside", "goalie_freeze", "rebound",
    "penalty_shot", "shootout_attempt",
})
_PLAYER_KEYS = frozenset({
    "player", "passer", "receiver", "interceptor", "shooter", "goalie",
    "blocker", "winner_player", "home_center", "away_center",
    "hitting_player", "target_player", "winner", "player_a", "player_b",
    "fouler", "scorer", "possession_player", "carrier", "opponent",
})
# Canonical same-timestamp ordering: presentation must be a function of
# the event *set*, not arrival order (MP chunks can reorder).  Priorities
# follow the sim's causal order at a whistle (snapshot, play, outcome,
# stoppage bookkeeping); content fingerprint breaks remaining ties.
_TYPE_PRIORITY = {
    "game_start": 0, "period_start": 1, "shootout_start": 2,
    "delayed_penalty": 3, "skate": 4, "faceoff": 5,
    "delayed_extra_attacker": 6, "goalie_pulled": 6,
    "pass": 7, "battle": 7, "hit": 7, "shot": 8,
    "goal": 9, "save": 9, "blocked_shot": 9, "missed_shot": 9,
    "rebound": 10, "penalty": 11, "fight": 11, "brawl": 11,
    "injury": 11, "icing": 11, "offside": 11, "goalie_freeze": 11,
    "penalty_shot": 12, "shootout_attempt": 12, "line_change": 13,
    "goalie_back": 14, "shootout_end": 15, "period_end": 16,
    "game_end": 17,
}


# ---------------------------------------------------------------------------
# Beta12 lane A: event-driven presentation sync (commentary <-> visuals)
# ---------------------------------------------------------------------------
# Beta11 presented on a uniform 6 game-s/wall-s clock and released every
# commentary line the pump tick the clock reached it.  Measured on a real
# GameSim stream (qa_beta12_laneA/measure.py, seed 7): 61% of commentary
# gaps were <0.2 wall-s (burst releases, several lines in one 50 ms pump
# tick), 59% of lines landed before the previous line's visual event had
# completed, and the median skater moved 2.0 ft/game-s -- commentary
# racing, tokens gliding: exactly Caleb's beta11 verdict.
#
# PresentationSync replaces the uniform clock with a time-warp driven by
# the event stream itself:
#   * A line is released when its visual event STARTS (present_t reaches
#     the event's t), never before -- no future-state leak (lane I).
#   * The NEXT line waits until the previous visual event has completed
#     in wall time AND a minimum readable dwell has elapsed.  Because
#     visual completion lives in game-time, the clock itself slows while
#     a visual is in flight / commentary is queued (dense action), and
#     fast-forwards through dead gaps (stoppage/quiet stretches with no
#     commentary due), so waiting does not turn into commentary lag
#     behind the scorebug.
#   * Highlights (goal/fight/...) preempt the dwell: they release at
#     visual start, then impose their longer dwell on what follows.
#   * Dwell shrinks adaptively if a queue somehow builds, bounding lag;
#     nothing is ever dropped (stats/box/text history stay complete).
#
# Rates are game-seconds per wall-second at speed multiplier 1.0.
# The base sits between two that testers turned down: 4.0 read as slow
# motion, 6.0 ran ahead of the commentary. Dwell lives on events only, so
# the clock can run fast while the words stay up long enough to read; it
# never freezes or rewinds, and its floor keeps dense action readable.
PRESENT_BASE_RATE = 5.0
PRESENT_DEAD_RATE = 15.0    # fast-forward ceiling in commentary-free gaps
PRESENT_MIN_RATE = 1.6      # floor while a visual/commentary queue drains
# Legibility floors at the fastest user speed: dwell scales with
# speed but a highlight line stays newest >=0.8 wall-s and a routine
# line >=0.10 even at 4x (beta12: goal dwell collapsed to 0.4).
_DWELL_FLOOR_HIGHLIGHT = 0.8
_DWELL_FLOOR_ROUTINE = 0.10

# How long (game-seconds) the visual a commentary line describes takes
# to complete: puck flight for pass/shot family (at beta12 caps a
# typical 30-45 ft pass flies ~0.55 game-s, a shot ~0.35), contact /
# celebration windows otherwise.  Used for dwell + clock slowing.
_VISUAL_DUR_GAME_S = {
    "pass": 0.55, "shot": 0.4, "save": 0.7, "goal": 2.6,
    "blocked_shot": 0.55, "missed_shot": 0.55, "hit": 0.8,
    "battle": 0.8, "faceoff": 1.1, "penalty": 1.4, "fight": 2.4,
    "brawl": 2.4, "icing": 1.0, "offside": 1.0, "goalie_freeze": 0.9,
    "line_change": 0.6, "penalty_shot": 2.0, "milestone": 1.2,
    "period_start": 1.2, "period_end": 1.4, "game_end": 1.5,
}
# Minimum wall-seconds a line stays the newest line (at speed 1.0)
# before the next routine line may replace it in ticker/LATEST.
_DWELL_WALL_S = {
    "goal": 1.6, "fight": 1.4, "brawl": 1.4, "penalty_shot": 1.2,
    "penalty": 0.85, "milestone": 0.9, "period_end": 1.0,
    "period_start": 0.8, "hit": 0.6, "save": 0.6, "shot": 0.5,
    "blocked_shot": 0.45, "missed_shot": 0.45, "faceoff": 0.55,
    "icing": 0.6, "offside": 0.6, "goalie_freeze": 0.55,
    # Beta13: pass 0.34 -> 0.36.  Pass lines now carry named, varied
    # commentary (watch _event_text uses ev["commentary"]); beta12's
    # identical "pass." repeats read as a ~10 wall-s centre hold.
    # 0.40 was measured and rejected: lag p95 +0.3 game-s at base
    # 4.6 for gap p50 0.42 vs 0.38 -- readability already fixed by
    # variety, dwell only needs a nudge.
    "battle": 0.32, "line_change": 0.28, "pass": 0.34,
}
_SYNC_HIGHLIGHTS = frozenset({
    "goal", "fight", "brawl", "penalty_shot", "milestone",
    "period_start", "period_end", "game_end",
})


def visual_duration_game_s(ev) -> float:
    """Game-seconds the visual event a commentary line describes lasts."""
    if isinstance(ev, dict):
        return _VISUAL_DUR_GAME_S.get(ev.get("type"), 0.6)
    return _VISUAL_DUR_GAME_S.get(getattr(ev, "type", None), 0.6)


def _dwell_wall_s(ev) -> float:
    """Line dwell: the commentary table's delay when the event was
    enriched at emit (Item 8), else the legacy per-type table."""
    if isinstance(ev, dict):
        delay = ev.get("commentary_delay_s")
        if isinstance(delay, (int, float)) and delay > 0:
            return float(delay)
        return _DWELL_WALL_S.get(ev.get("type"), 0.4)
    return _DWELL_WALL_S.get(getattr(ev, "type", None), 0.4)


def _is_highlight(ev) -> bool:
    """Highlight = commentary priority >= 85 when enriched (goal,
    fight, milestone, injury, period/game boundaries...), else the
    legacy highlight type set for unenriched streams."""
    if isinstance(ev, dict):
        prio = ev.get("commentary_priority")
        if isinstance(prio, (int, float)):
            return prio >= 85
        return ev.get("type") in _SYNC_HIGHLIGHTS
    return getattr(ev, "type", None) in _SYNC_HIGHLIGHTS


class PresentationSync:
    """Event-driven presentation clock + commentary release gate.

    Pure logic (no Qt): watch.py feeds it the pending non-skate event
    stream and calls advance() per render tick; tests drive it
    directly.  Events are dicts with at least {"t", "type"} in
    nondecreasing t order (the sim stream's release order).

    advance(wall_dt, speed, max_t, dwell_speed) -> (present_t, [released])
      wall_dt: real seconds since last call (already clamped by caller)
      speed:   clock multiplier (user speed x big-moment slow factor)
      max_t:   never present beyond this game-t (sim production frontier)
      dwell_speed: user speed alone.  Dwell must NOT inherit the
        slow-mo factor: beta12 divided dwell by the slowed speed, so
        a routine line released inside a goal slow-mo imposed up to
        0.34/0.22 = 1.5 wall-s of extra dwell -- slow motion compounding
        itself.  Clock slows for the moment; words keep user pace.

    Beta13 ledger rule (Chris bounce, adopted): this object is the
    ONE clock/event ledger.  Every renderer (scorebug score/shots,
    centre ticker, LATEST, banner) is a pure function of released
    ledger events + present_t; the physics snapshot supplies only
    positions/period/clock.  Beta12 let the snapshot flip the
    scorebug at goal visual-start while the GOAL line waited ~2
    wall-s behind the routine queue (footage t182 vs t184) -- two
    ledgers, one screen.  Highlights now flush the stale routine
    queue ahead of them in the SAME advance() call, so goal text,
    score, shots and banner land as one atomic transaction.
    """

    def __init__(self, base_rate=PRESENT_BASE_RATE):
        self.base_rate = float(base_rate)
        self.present_t = 0.0
        self.wall_t = 0.0
        self.rate = self.base_rate   # game-s/wall-s in force last tick
        self._events = []            # pending commentary events
        self._head = 0               # index of next unreleased event
        self._next_release_wall = 0.0
        self._visual_until_t = 0.0   # game-t current visual completes
        self.released_count = 0
        # Released-ledger state: score/last event as PRESENTED, never
        # as produced.  Renderers read this, not the snapshot/sim.
        self.ledger_score = {"home": 0, "away": 0}
        self.ledger_last = None      # last released event dict

    # -- stream intake -------------------------------------------------
    def set_events(self, events):
        """Replace the pending stream (measure/tests: whole game)."""
        self._events = list(events)
        self._head = 0

    def extend(self, events):
        """Append newly arrived events (live watch pump)."""
        self._events.extend(events)

    def reset(self):
        self.present_t = 0.0
        self.wall_t = 0.0
        self.rate = self.base_rate
        self._events = []
        self._head = 0
        self._next_release_wall = 0.0
        self._visual_until_t = 0.0
        self.released_count = 0
        self.ledger_score = {"home": 0, "away": 0}
        self.ledger_last = None

    @property
    def pending_count(self):
        return len(self._events) - self._head

    def _queue_depth(self):
        """Events whose visual has started but line not yet released."""
        n = 0
        for ev in self._events[self._head:self._head + 24]:
            if float(ev.get("t") or 0.0) <= self.present_t:
                n += 1
            else:
                break
        return n

    def _rate_for(self, speed):
        """Time-warp: slow in dense action, fast-forward dead gaps."""
        base = self.base_rate * speed
        nxt = self._events[self._head] if self._head < len(self._events) \
            else None
        if nxt is None:
            return base
        gap = float(nxt.get("t") or 0.0) - self.present_t
        queue = self._queue_depth()
        if queue >= 2:
            # Commentary/visual backlog: let it drain instead of
            # racing ahead of the words.  Floor keeps tokens skating
            # (never a freeze), scaled by user speed.
            return max(PRESENT_MIN_RATE * speed,
                       base / (1.0 + 0.85 * (queue - 1)))
        if gap > 4.0:
            # Dead stretch (stoppage/quiet): no commentary due for
            # >4 game-s, compress it.  Ramp with gap so the speedup
            # itself does not lurch; ceiling keeps line-change /
            # faceoff-reset skating readable, not a blur.
            # Beta14 lane A: dead warp fired during live play
            # (96% >5ft darts at rate>base). Cap warp unless gap
            # is a true stoppage (>12 game-s no commentary).
            cap = PRESENT_DEAD_RATE * speed if gap > 12.0 else base * 1.4
            return min(cap, base + (gap - 4.0) * 0.9 * speed)
        if self.present_t < self._visual_until_t:
            # A visual (flight/contact/celebration) is still
            # completing: ease the clock so it gets its wall time
            # before the next line can land.
            return base * 0.72
        return base

    def _highlight_flush_until(self):
        """Index of first due highlight, or None.

        A highlight whose visual has started must not wait behind
        stale routine lines: beta12 goal text lagged visual start by
        p50 0.60 / max 1.70 wall-s on the seed-7 stream (footage
        ~2s) while the snapshot scorebug had already flipped.  The
        routine lines ahead are flushed in the same tick -- they
        still enter feed/LATEST history in order, nothing is dropped,
        but they no longer hold the goal hostage to their dwell.
        """
        for i in range(self._head,
                       min(len(self._events), self._head + 32)):
            ev = self._events[i]
            if float(ev.get("t") or 0.0) > self.present_t:
                return None
            if _is_highlight(ev):
                return i
        return None

    def advance(self, wall_dt, speed=1.0, max_t=None, dwell_speed=None):
        # Beta13: cap 0.4 -> 0.6 to match watch dt clamp; under
        # ~600ms GUI ticks the old cap discarded half the wall time
        # and the clock presented slow motion (footage eff. 2.75).
        wall_dt = max(0.0, min(0.6, float(wall_dt or 0.0)))
        speed = max(0.05, float(speed or 1.0))
        dwell_speed = max(0.05, float(dwell_speed or speed))
        self.wall_t += wall_dt
        self.rate = self._rate_for(speed)
        self.present_t += wall_dt * self.rate
        if max_t is not None:
            self.present_t = min(self.present_t,
                                 max(self.present_t - wall_dt * self.rate,
                                     float(max_t)))
        released = []
        flush_until = self._highlight_flush_until()
        while self._head < len(self._events):
            ev = self._events[self._head]
            t = float(ev.get("t") or 0.0)
            if t > self.present_t:
                break    # visual has not started: never release early
            et = ev.get("type")
            flushing = flush_until is not None and \
                self._head <= flush_until
            if not _is_highlight(ev) and not flushing and \
                    self.wall_t < self._next_release_wall:
                # Previous visual/dwell still running: next line waits.
                # Adaptive shrink is baked into _next_release_wall at
                # release time (queue depth then), so lag is bounded.
                break
            self._head += 1
            self.released_count += 1
            released.append(ev)
            # Ledger transaction: presented score/last-event move only
            # here, atomically with the line that announces them.
            if isinstance(ev.get("home_score"), (int, float)) and \
                    isinstance(ev.get("away_score"), (int, float)):
                self.ledger_score = {
                    "home": int(ev["home_score"]),
                    "away": int(ev["away_score"])}
            self.ledger_last = ev
            self._visual_until_t = max(self._visual_until_t,
                                       t + visual_duration_game_s(ev))
            queue = self._queue_depth()
            dwell = _dwell_wall_s(ev) / dwell_speed
            if queue >= 2:
                # Bounded shrink: dwell never collapses back to the
                # beta11 burst-release (synthetic continuous-burst
                # test caught median gap 0.17 wall-s uncapped).
                # Beta13 measured stronger shrink (1.9/0.7, 2.2/0.8):
                # lag p95 -0.1/-0.3 but frac gaps <0.2s 4% -> 10/12%
                # -- burst release creeping back.  Rejected; the
                # remaining ~4% sub-0.2 gaps are highlight-flush
                # same-tick releases, by design.
                dwell /= min(1.7, 1.0 + 0.6 * (queue - 1))
            # Legibility floor at fastest speed (see constants).
            floor = (_DWELL_FLOOR_HIGHLIGHT if _is_highlight(ev)
                     else _DWELL_FLOOR_ROUTINE)
            dwell = max(floor, dwell)
            self._next_release_wall = self.wall_t + dwell
            if _is_highlight(ev):
                # One highlight per tick at most; its dwell then
                # governs what follows.
                break
        # Compact consumed prefix occasionally (live stream is long).
        if self._head > 2000:
            del self._events[:self._head]
            self._head = 0
        return self.present_t, released



class VisualizerEngine:
    """Deterministic presentation engine over the authoritative PBP stream.

    Motion constants are in feet per GAME-second (the stream's `t`), like
    pbp_visual_sim's *_GS constants; `game_rate` converts playback wall
    time to game time (default 4.0, matching PBPVisualSim.GAME_RATE)."""

    DT = 1.0 / 15.0             # fixed integration step (beta14 1/30 broke accel/line-change QA, reverted)
    CHECKPOINT_DT = 10.0        # scrub checkpoint spacing, game-seconds
    GAME_RATE = 4.0
    # Beta12 lane A speed calibration (Caleb beta11: "animations dont
    # keep up with the commentary. Every player and puck seems to be
    # moving in slow motion").  Root cause was a units mismatch, not
    # fps: the presentation clock ran 6 game-s/wall-s while motion was
    # capped at roughly HALF real hockey speed in game-time (cruise
    # 13 ft/game-s ~ 9 mph, shot 72 ~ 49 mph) and arrive-easing kept
    # the median skater at 2.0 ft/game-s (measured, qa_beta12_laneA).
    # Commentary therefore raced at ~10 lines/6 wall-s in bursts while
    # tokens glided.  Constants below are now real hockey speeds in
    # game-time (rink 200 ft: cruise ~24 ft/s, bursts ~34, passes
    # ~65, shots ~118 = 80 mph), and watch.py presents at a matched
    # ~4 game-s/wall-s base with event-driven sync, so wall-clock motion
    # is at least as fast as beta11 while each visual event gets
    # roughly twice the wall time to complete before the next line.
    MAX_SPEED = 24.0            # skater cruise, ft/game-s (~16 mph)
    BURST_SPEED = 34.0          # carrier / receiver / F1 pressure (~23 mph)
    GOALIE_SPEED = 12.0
    ACCEL = 44.0                # ft/game-s^2
    DECEL = 56.0
    JERK = 440.0                # ft/game-s^3 accel ramp cap
    TARGET_TAU = 0.14           # s, steering-target smoothing
    PASS_SPEED = 64.0
    SHOT_SPEED = 118.0
    LOOSE_SPEED = 40.0
    SETTLE_SPEED = 54.0
    # Puck flight physics (ft / game-s).  Caps are PEAK speeds: a flight
    # accelerates from the puck's current velocity toward its target,
    # cruises at most at the cap, and brakes into arrivals that are not
    # impacts (shots keep their speed into the goalie/blocker/net).
    # A deflection may *retain* incoming shot speed briefly; it decays
    # under the accel cap and is never increased past what arrived.
    PUCK_SPEED_CAPS = {"shot": 118.0, "pass": 68.0, "settle": 54.0,
                       "rebound": 58.0, "deflect": 58.0, "scatter": 58.0,
                       "loose": 42.0}
    PUCK_ACCEL = {"shot": 900.0, "pass": 420.0, "settle": 380.0,
                  "rebound": 650.0, "deflect": 650.0, "scatter": 600.0,
                  "loose": 340.0}
    PUCK_BRAKE = {"shot": 0.0, "pass": 260.0, "settle": 260.0,
                  "rebound": 220.0, "deflect": 220.0, "scatter": 200.0,
                  "loose": 180.0}
    PUCK_SUBSTEP = 1.0 / 60.0     # puck physics step, game-seconds
    BOARD_RESTITUTION = 0.55      # puck banks off the boards
    BOARD_FRICTION = 0.08         # tangential bleed while rimming
    NET_RESTITUTION = 0.35        # frame bars / netting
    CARRIER_OFFSET_FT = 1.7       # puck ahead of the carrier's skates
    CARRIER_OFFSET_RATE = 20.0    # stickhandle swing speed, ft/game-s
    CARRIER_ENTER_FT = 2.6        # max puck-carrier gap to call it held

    def __init__(self, home_team=None, away_team=None, game_rate=None):
        self.home_name = self._team_name(home_team, "Home")
        self.away_name = self._team_name(away_team, "Away")
        self.game_rate = _safe_float(game_rate, lo=0.01, hi=1000.0) \
            or self.GAME_RATE
        self.roster = {}                    # pid -> PlayerInfo
        self._events = []                   # list[_Recorded], arrival order
        self._sorted = []                   # canonical (t, priority, key)
        self._seen_keys = {}                # fingerprint -> _Recorded
        self._slot_cache = {}               # formation_slots memo
        self._assign_cache = {}
        # Held by whoever reads or changes the checkpoints and the builder.
        self._cp_lock = threading.RLock()
        self._prebuild_thread = None
        self._prebuild_stop = None
        self._checkpoints = {}              # int -> (t, state, next_idx)
        self.playhead = 0.0
        self.playing = False
        self.speed = 1.0
        self._last_moment_seq = None
        # Incremental playback cache (advance_playback): the state at
        # _live_t, advanced in place frame to frame instead of
        # reconstructing from a checkpoint on every tick.  frame_at()
        # remains the pure scrub path and is unchanged.
        self._live_state = None
        self._live_idx = 0
        self._live_t = None
        # Incremental canonical checkpoint builder (see advance_playback).
        self._builder_state = None
        self._builder_idx = 0
        self._builder_t = None
        if home_team is not None and not isinstance(home_team, str):
            self.register_team("home", home_team)
        if away_team is not None and not isinstance(away_team, str):
            self.register_team("away", away_team)

    # -- identity ---------------------------------------------------------
    @staticmethod
    def _team_name(team, default):
        if team is None:
            return default
        if isinstance(team, str):
            return team
        return str(getattr(team, "team_name", None) or default)

    def side_of_team(self, team_name):
        name = _safe_str(team_name, limit=200)
        if name is None:
            return None
        if name == self.home_name:
            return "home"
        if name == self.away_name:
            return "away"
        if name in ("home", "away"):
            return name
        return None

    def register_player(self, player, side=None, role=None, name=None,
                        number=None):
        """Register roster identity (side/role/name) for a player id or
        Player-like object.  Register before load_events for replay files
        so frames are reproducible; late registration invalidates the
        scrub checkpoints (frames may gain correct roles/sides).
        Corrupt ids (unhashable / NaN) are ignored, never raised."""
        pid = _safe_pid(getattr(player, "id", player))
        if pid is None:
            return None
        info = self.roster.get(pid) or PlayerInfo(pid=pid)
        before = (info.side, info.role, info.name, info.number,
                  info.archetype)
        team_name = getattr(player, "team_name", None)
        if side not in ("home", "away"):
            side = None
        info.side = side or info.side or self.side_of_team(team_name)
        info.role = (_norm_role(role) or
                     _norm_role(getattr(player, "primary_position", None)) or
                     info.role)
        info.name = (_safe_str(name) or
                     _safe_str(getattr(player, "full_name", None)) or
                     _safe_str(getattr(player, "name", None)) or
                     info.name or "")
        num = number if number is not None else getattr(
            player, "jersey_number", None)
        num = _safe_int(num, lo=0, hi=999)
        if num is not None:
            info.number = num
        # Archetype + style profile: how he moves, not just where he
        # lines up. Read from the player object (authoritative roster);
        # replay stubs without attributes stay neutral.
        _arch = _safe_str(getattr(player, "archetype", None), limit=60)
        if _arch or getattr(player, "skating", None) is not None:
            try:
                from player_archetypes import (get_archetype as _ga_v,
                                               style_profile as _sp_v)
                info.archetype = _arch or _ga_v(player)
                info.style = _sp_v(player)
            except Exception:
                if _arch:
                    info.archetype = _arch
        self.roster[pid] = info
        if self._events and before != (info.side, info.role, info.name,
                                       info.number, info.archetype):
            with self._cp_lock:
                self._checkpoints.clear()
                self._live_state = None
                self._live_t = None
                self._builder_state = None
                self._builder_t = None
        return info

    def register_team(self, side, team):
        """Register a whole Team-like object (uses .roster / .team_name)."""
        if side not in ("home", "away"):
            return self
        name = self._team_name(team, None)
        if name:
            if side == "home":
                self.home_name = name
            else:
                self.away_name = name
        roster = getattr(team, "roster", None)
        if isinstance(roster, (list, tuple)):
            for p in roster[:200]:
                self.register_player(p, side=side)
        return self

    def register_roster(self, side, players):
        if isinstance(players, (list, tuple)):
            for p in players[:200]:
                self.register_player(p, side=side)
        return self

    # -- ingest -----------------------------------------------------------
    def attach_to_sim(self, sim):
        """Subscribe to a GameSim's pbp_listeners (read-only).  Returns the
        callback so the host can detach it.  The engine never calls back
        into the sim."""
        cb = self.feed
        sim.pbp_listeners.append(cb)
        return cb

    @classmethod
    def from_events(cls, events, home_team=None, away_team=None):
        eng = cls(home_team, away_team)
        eng.load_events(events)
        return eng

    def load_events(self, events):
        if isinstance(events, (list, tuple)):
            for ev in events[:MAX_EVENTS]:
                self.feed(ev)
        return self

    def feed(self, ev):
        """Consume one authoritative event dict (live or recorded).

        Untrusted-input contract: never raises, never hangs.  Corrupt
        payloads are sanitized field-by-field; an event with a
        non-finite / absurd timestamp is dropped outright (it would
        otherwise make duration and scrub-to-end unbounded).  Exact
        duplicates (replayed MP chunk / replay file) are dropped.
        Ordering is canonical -- (t, type priority, content
        fingerprint) -- so the same event set presents identically
        regardless of arrival order."""
        with self._cp_lock:
            return self._feed_locked(ev)

    def _feed_locked(self, ev):
        if not isinstance(ev, dict) or len(self._events) >= MAX_EVENTS:
            return None
        try:
            data = {}
            for key, value in list(ev.items())[:64]:
                skey = key if isinstance(key, str) else _safe_str(key, 64)
                if skey:
                    data[skey] = self._normalize_value(skey, value)
        except Exception:
            return None
        if _safe_float(data.get("attack_dir_home"), default=1.0) < 0:
            _mirror_ends(data)
        etype = _safe_str(data.get("type"), limit=64)
        etype = etype.strip().lower() if etype else "unknown"
        if not etype.replace("_", "").isalnum():
            etype = "unknown"
        data["type"] = etype
        raw_t = data.get("t")
        if raw_t is None:  # derive from period/elapsed like _emit_pbp
            period = _safe_period(data.get("period")) or 1
            elapsed = _safe_float(data.get("elapsed"), default=0.0,
                                  lo=0.0, hi=1200.0)
            t = (period - 1) * 1200.0 + elapsed
        else:
            t = _safe_float(raw_t)
            if t is None or t < 0.0 or t > MAX_EVENT_T:
                return None     # corrupt timestamp: drop, don't clamp
        data["t"] = t
        key = _fingerprint(etype, t, data)
        existing = self._seen_keys.get(key)
        if existing is not None:
            return existing     # exact duplicate: one cue, one score
        rec = _Recorded(seq=0, t=t, type=etype, data=data, key=key)
        self._seen_keys[key] = rec
        self._events.append(rec)
        # Canonical insertion; renumber seq to sorted position so
        # last_event_seq / Moment.seq are arrival-order independent.
        # Beta11 lane G: live streams arrive in canonical order, so the
        # append case must be O(1) -- bisect-insert + renumber made
        # feed() O(n) per event / O(n^2) per game on the GUI thread
        # (measured pump blocks of 0.7-4s = the slideshow choppiness).
        sort_key = (t, _TYPE_PRIORITY.get(etype, 8), key)
        if self._sorted:
            last = self._sorted[-1]
            last_key = (last.t, _TYPE_PRIORITY.get(last.type, 8), last.key)
        else:
            last_key = None
        if last_key is None or sort_key >= last_key:
            rec.seq = len(self._sorted)
            self._sorted.append(rec)
        else:
            import bisect
            pos = bisect.bisect_left(
                self._sorted, sort_key,
                key=lambda r: (r.t, _TYPE_PRIORITY.get(r.type, 8), r.key))
            self._sorted.insert(pos, rec)
            for i in range(pos, len(self._sorted)):
                self._sorted[i].seq = i
        # Invalidate checkpoints this event can affect.  Handlers peek
        # up to 4 s ahead (shot outcome / freeze), so a checkpoint
        # built live before this event arrived may already contain a
        # flight aimed without it: invalidate from t-4, not just t.
        # That is what makes live-fed == recorded-replay frame_at.
        for idx in [i for i, (ct, _s, _n) in self._checkpoints.items()
                    if ct >= t - 4.0]:
            del self._checkpoints[idx]
        if self._builder_t is not None and t <= self._builder_t + 4.0:
            self._builder_state = None
            self._builder_t = None
        if self._live_t is not None and t <= self._live_t + 4.0:
            # Live state may contain a peek-aimed flight this event
            # changes; rebuild it on next playback tick.
            if t <= self._live_t:
                self._live_state = None
                self._live_t = None
        return rec

    def _normalize_value(self, key, value, _depth=0):
        """Coerce one payload field to a finite/bounded/hashable form."""
        if _depth > 4:
            return None
        if key in _PLAYER_KEYS or (
                hasattr(value, "id") and hasattr(value, "primary_position")):
            if value is None:
                return None
            if isinstance(value, (int, str, float)) and \
                    not isinstance(value, bool):
                return _safe_pid(value)
            self.register_player(value)
            return _safe_pid(getattr(value, "id", None))
        if key == "positions":
            if not isinstance(value, dict):
                return {}
            out = {}
            for pid, pos in list(value.items())[:64]:
                spid, pair = _safe_pid(pid), _safe_pair(pos)
                if spid is not None and pair is not None:
                    out[spid] = pair
            return out
        if key in ("on_ice_home", "on_ice_away", "players_on",
                   "players_off", "incoming", "outgoing", "on", "off",
                   "assists"):
            if not isinstance(value, (list, tuple)):
                return [] if key != "assists" else []
            out = []
            for v in value[:32]:
                pid = self._normalize_value("player", v, _depth + 1) \
                    if hasattr(v, "id") else _safe_pid(v)
                if pid is not None and pid not in out:
                    out.append(pid)
            return out[:6] if key.startswith("on_ice") else out
        if key == "jobs":
            if not isinstance(value, dict):
                return {}
            out = {}
            for pid, code in list(value.items())[:64]:
                spid = _safe_pid(pid)
                if spid is not None:
                    out[spid] = _safe_str(code, limit=64) or ""
            return out
        if key == "phases":
            if not isinstance(value, dict):
                return {}
            return {(_safe_str(k, 200) or ""):
                    (_safe_str(v, 64) or "")
                    for k, v in list(value.items())[:16]}
        if key in _SPOT_KEYS:
            return _safe_pair(value)
        if key == "period":
            return _safe_period(value)
        if key == "clock":
            return _safe_clock(value)
        if key in ("home_score", "away_score"):
            return _safe_int(value, lo=0, hi=99)
        if key == "minutes":
            return _safe_minutes(value)
        if key in ("faceoff_x",):
            return _safe_float(value, lo=-60.0, hi=260.0)
        if key in ("faceoff_y",):
            return _safe_float(value, lo=-60.0, hi=145.0)
        if key in ("elapsed", "magnitude", "impact_value"):
            return _safe_float(value, lo=-10000.0, hi=10000.0)
        if key in ("t",):
            return _safe_float(value)
        if isinstance(value, bool) or value is None:
            return value
        if isinstance(value, (int, float)):
            return value if math.isfinite(value) else None
        if isinstance(value, str):
            return value[:500]
        if isinstance(value, dict):
            out = {}
            for k, v in list(value.items())[:64]:
                skey = k if isinstance(k, str) else _safe_str(k, 64)
                if skey:
                    out[skey] = self._normalize_value(
                        skey, v, _depth + 1)
            return out
        if isinstance(value, (list, tuple)):
            return [self._normalize_value(key, v, _depth + 1)
                    for v in value[:64]]
        # Team-like / enum-like objects: keep a bounded string form.
        return _safe_str(value)

    @property
    def events(self):
        """Recorded events in chronological (t, seq) order, as dicts."""
        return [dict(r.data, type=r.type, t=r.t, seq=r.seq)
                for r in self._sorted]

    @property
    def duration(self):
        return self._sorted[-1].t if self._sorted else 0.0

    # -- playback controls --------------------------------------------------
    def play(self):
        self.playing = True
        return self.frame_at(self.playhead)

    def pause(self):
        self.playing = False
        return self.frame_at(self.playhead)

    def toggle_play(self):
        self.playing = not self.playing
        return self.frame_at(self.playhead)

    def set_speed(self, speed):
        self.speed = _safe_float(speed, default=1.0, lo=0.05, hi=32.0)
        return self.speed

    def _clamp_t(self, t):
        out = _safe_float(t, default=0.0)
        if self._sorted:
            return max(0.0, min(out, self.duration))
        return max(0.0, min(out, MAX_EVENT_T))

    def advance(self, real_dt):
        """Advance the playback clock by wall-clock seconds; return frame."""
        dt = _safe_float(real_dt, default=0.0, lo=0.0, hi=3600.0)
        if self.playing and dt > 0:
            self.playhead = min(
                self.duration,
                self.playhead + dt * self.game_rate * self.speed)
            if self.playhead >= self.duration:
                self.playing = False
        return self.frame_at(self.playhead)

    def advance_playback(self, real_dt):
        """advance() for the render loop: same clock, incremental frame.

        frame_at() reconstructs from the nearest 10s checkpoint on
        every call -- right for scrub determinism, wrong for a 30fps
        window.  This keeps one live state and integrates only the
        elapsed slice.  Scores, carrier, possession and event
        application are identical to frame_at(); skater positions can
        differ by integration-step alignment (sub-foot) because step
        boundaries follow tick times instead of checkpoint times.
        Seeking backwards (or an out-of-order live event) drops the
        cache and rebuilds via _state_at.

        Each tick also spends a ~0.3 ms CPU budget incrementally
        building scrub checkpoints (canonical builder, identical
        checkpoints to _state_at), so the first scrub after watching
        is warm instead of a multi-second cold build (Slice D2)."""
        dt = _safe_float(real_dt, default=0.0, lo=0.0, hi=3600.0)
        if self.playing and dt > 0:
            self.playhead = min(
                self.duration,
                self.playhead + dt * self.game_rate * self.speed)
            if self.playhead >= self.duration:
                self.playing = False
        frame = self.playback_frame()
        if not self._prebuilding():
            self._build_checkpoints_budget(0.00015)
        return frame

    def playback_frame(self):
        """Frame at the playhead via the incremental live state."""
        t = self._clamp_t(self.playhead)
        if self._live_state is None or self._live_t is None \
                or t < self._live_t - 1e-9:
            self._live_state, self._live_idx = self._state_at(t)
        elif t > self._live_t + 1e-9:
            self._live_idx = self._advance_state(
                self._live_state, t, self._live_idx)
        self._live_t = t
        return self._make_frame(self._live_state, t)

    def seek(self, t):
        self.playhead = self._clamp_t(t)
        return self.frame_at(self.playhead)

    def seek_ready(self, t):
        """True when frame_at(t) is cheap (checkpoint within 10 game-s)."""
        cp = int(self._clamp_t(t) // self.CHECKPOINT_DT)
        return (cp == 0 or cp in self._checkpoints
                or cp - 1 in self._checkpoints)

    def seek_async(self, t):
        """Non-blocking seek: set playhead, kick prebuild, return ready.
        Caller shows progress + keeps last frame until seek_ready()."""
        self.playhead = self._clamp_t(t)
        if not self.seek_ready(self.playhead):
            self.start_checkpoint_prebuild()
        return self.seek_ready(self.playhead)

    def build_toward(self, t, budget_s=0.008):
        """Spend <=~budget_s building checkpoints toward t (UI slice)."""
        if self.seek_ready(t):
            return True
        if self._cp_lock.acquire(timeout=0.002):
            try:
                self._build_checkpoints_budget(max(0.0005, budget_s))
            finally:
                self._cp_lock.release()
        return self.seek_ready(t)

    def scrub_fraction(self, frac):
        """Full-game scrub: frac 0..1 across the whole recorded stream."""
        frac = _safe_float(frac, default=0.0, lo=0.0, hi=1.0)
        return self.seek(frac * self.duration)

    def scrub_to(self, t):
        return self.seek(t)

    def rewind(self, seconds=10.0):
        return self.seek(self.playhead -
                         _safe_float(seconds, default=10.0))

    def fast_forward(self, seconds=10.0):
        return self.seek(self.playhead +
                         _safe_float(seconds, default=10.0))

    # -- big moments --------------------------------------------------------
    def big_moments(self):
        out = []
        for r in self._sorted:
            if not self._is_big(r):
                continue
            side = self._event_side(r.data)
            label = r.type.replace("_", " ").title()
            pid = r.data.get("shooter") or r.data.get("player")
            info = self.roster.get(pid)
            if info and info.name:
                label = "%s: %s" % (label, info.name)
            out.append(Moment(seq=r.seq, t=r.t, type=r.type, label=label,
                              side=side))
        return out

    @staticmethod
    def _is_big(rec):
        if rec.type in BIG_MOMENT_TYPES:
            return True
        if rec.type in ("save", "hit") and rec.data.get("impact") == "big" \
                and rec.data.get("story"):
            return True
        if rec.type == "milestone" and rec.data.get("kind") == "hat_trick":
            return True
        return False

    def next_big_moment(self, from_t=None):
        """Peek the next big moment after from_t (default: playhead)."""
        t0 = self.playhead if from_t is None else _safe_float(from_t, default=self.playhead)
        for m in self.big_moments():
            if m.t > t0 + 0.01:
                return m
        return None

    def jump_to_next_big_moment(self, lead_in=6.0, play=True):
        """Seek to lead_in game-seconds before the next big moment.
        Returns the Moment, or None if there is no later moment."""
        moments = self.big_moments()
        target = None
        for m in moments:
            if m.t <= self.playhead + 0.01:
                continue
            if m.seq == self._last_moment_seq and \
                    self.playhead < m.t - 0.01:
                continue  # already cued this one; user wants the next
            target = m
            break
        if target is None:
            return None
        self._last_moment_seq = target.seq
        self.seek(max(0.0, target.t - max(0.0, _safe_float(lead_in, default=6.0))))
        if play:
            self.playing = True
        return target

    def jump_to_previous_big_moment(self, lead_in=6.0, play=True):
        moments = [m for m in self.big_moments()
                   if m.t < self.playhead - max(0.0, _safe_float(lead_in, default=6.0)) - 0.01]
        if not moments:
            return None
        target = moments[-1]
        self._last_moment_seq = target.seq
        self.seek(max(0.0, target.t - max(0.0, _safe_float(lead_in, default=6.0))))
        if play:
            self.playing = True
        return target

    # -- frame reconstruction ---------------------------------------------
    # Checkpoint building integrates at BUILD_DT == DT: a coarser
    # build step measurably broke the accel cap at checkpoint
    # boundaries (velocity discontinuity vs the fine approach), so
    # cold-seek speed comes from the incremental builder during
    # playback plus hot-loop optimization, not bigger steps.
    BUILD_DT = DT

    def frame_at(self, t):
        """Deterministic frame at game-time t (full-game scrub/rewind)."""
        t = self._clamp_t(t)
        state, idx = self._state_at(t)
        return self._make_frame(state, t)

    def current_frame(self):
        return self.frame_at(self.playhead)

    def _checkpoint0(self):
        if 0 not in self._checkpoints:
            self._checkpoints[0] = (0.0, _State(), 0)
        return self._checkpoints[0]

    def _prebuilding(self):
        return self._prebuild_thread is not None \
            and self._prebuild_thread.is_alive()

    def start_checkpoint_prebuild(self):
        """Build the scrub checkpoints on a thread of their own. False when
        one is already at work."""
        if self._prebuilding():
            return False
        stop = self._prebuild_stop = threading.Event()

        def run():
            while not stop.is_set():
                # Quick while paused or seeking, light while playing, so
                # it never costs the picture a frame.
                playing = self.playing
                with self._cp_lock:
                    self._build_checkpoints_budget(
                        0.001 if playing else 0.004)
                    done = self.checkpoint_progress() >= 1.0
                if done:
                    return
                stop.wait(0.009 if playing else 0.002)

        self._prebuild_thread = threading.Thread(
            target=run, daemon=True, name="pd-cp-prebuild")
        self._prebuild_thread.start()
        return True

    def stop_checkpoint_prebuild(self):
        if self._prebuild_stop is not None:
            self._prebuild_stop.set()

    def checkpoint_progress(self):
        # Checkpoint 0 counts too.
        total = int(self.duration // self.CHECKPOINT_DT) + 1
        return min(1.0, len(self._checkpoints) / total)

    def _state_at(self, t):
        with self._cp_lock:
            return self._state_at_locked(t)

    def _state_at_locked(self, t):
        # Nearest checkpoint at or before t; build checkpoints on the way.
        self._checkpoint0()
        cp_idx = int(t // self.CHECKPOINT_DT)
        best = 0
        for i in range(cp_idx, 0, -1):
            if i in self._checkpoints:
                best = i
                break
        cur, saved, idx = self._checkpoints[best]
        state = saved.copy()
        # Build intermediate checkpoints up to t so later scrubs are
        # cheap and identical to a from-scratch reconstruction.
        next_cp = (best + 1) * self.CHECKPOINT_DT
        while next_cp <= t:
            idx = self._advance_state(state, next_cp, idx,
                                      max_dt=self.BUILD_DT)
            self._checkpoints[int(next_cp // self.CHECKPOINT_DT)] = (
                next_cp, state.copy(), idx)
            next_cp += self.CHECKPOINT_DT
        idx = self._advance_state(state, t, idx)
        return state, idx

    def _build_checkpoints_budget(self, budget_s):
        """Incrementally build missing scrub checkpoints, ~budget_s CPU.

        The builder is canonical: it starts from an existing
        checkpoint and advances at BUILD_DT exactly as _state_at
        would, capturing each checkpoint it crosses, so checkpoints
        built during playback are identical to cold-built ones and
        frame_at determinism is untouched.  Called per playback tick;
        over a watched game the whole timeline becomes warm."""
        if not self._sorted or budget_s <= 0:
            return
        import time as _time
        # Wall clock: process_time adds up every thread.
        deadline = _time.perf_counter() + budget_s
        self._checkpoint0()
        max_cp = int(self.duration // self.CHECKPOINT_DT)
        while _time.perf_counter() < deadline:
            if self._builder_state is None:
                # First missing checkpoint; start from its predecessor.
                missing = None
                for i in range(1, max_cp + 1):
                    if i not in self._checkpoints:
                        missing = i
                        break
                if missing is None:
                    return
                cur, saved, idx = self._checkpoints[missing - 1]
                self._builder_state = saved.copy()
                self._builder_idx = idx
                self._builder_t = cur
            target_cp = (int(self._builder_t // self.CHECKPOINT_DT)
                         + 1) * self.CHECKPOINT_DT
            if target_cp > self.duration:
                self._builder_state = None
                self._builder_t = None
                return
            # Advance in small slices so one tick never blows budget
            # by a whole 10 s checkpoint interval.
            slice_end = min(target_cp, self._builder_t + 0.05)
            self._builder_idx = self._advance_state(
                self._builder_state, slice_end, self._builder_idx,
                max_dt=self.BUILD_DT)
            self._builder_t = slice_end
            if slice_end >= target_cp - 1e-9:
                self._checkpoints[
                    int(target_cp // self.CHECKPOINT_DT)] = (
                        target_cp, self._builder_state.copy(),
                        self._builder_idx)

    def _advance_state(self, st, to_t, idx, max_dt=None):
        """Integrate state forward to to_t, applying events in order.

        Step boundaries are canonical: the DT grid (or BUILD_DT grid
        while building checkpoints) and event times, never the
        caller's tick times except for the final partial step to
        to_t itself."""
        max_dt = max_dt or self.DT
        events = self._sorted
        while True:
            # Apply every event due at the current instant.
            while idx < len(events) and events[idx].t <= st.t + 1e-9 \
                    and events[idx].t <= to_t + 1e-9:
                self._apply_event(st, events[idx], idx)
                idx += 1
            if st.t >= to_t - 1e-12:
                break
            next_ev_t = events[idx].t if idx < len(events) else to_t
            grid = (int(st.t / max_dt + 1e-9) + 1) * max_dt
            step_end = min(to_t, grid, max(st.t, next_ev_t))
            if step_end <= st.t + 1e-12:
                step_end = min(to_t, st.t + max_dt)
            self._integrate(st, step_end - st.t)
            st.t = step_end
        st.t = to_t
        return idx

    # -- event application --------------------------------------------------
    def _event_side(self, data):
        for key in ("scoring_team", "attacking_team", "winner_team", "team",
                    "defending_team"):
            side = self.side_of_team(data.get(key))
            if side:
                return side
        for key in ("shooter", "player", "passer", "goalie", "winner_player"):
            info = self.roster.get(data.get(key))
            if info and info.side:
                return info.side
        return None

    def _ensure_skater(self, st, pid, side=None, role=None, pos=None,
                       spawn="bench"):
        """Get/create a skater record.  spawn: bench|pos|center."""
        pid = _safe_pid(pid)
        if pid is None:
            return None
        if side not in ("home", "away"):
            side = None
        info = self.roster.get(pid)
        if side is None and info:
            side = info.side
        if role is None and info:
            role = info.role
        role = _norm_role(role) or role
        sk = st.skaters.get(pid)
        if sk is None:
            side = side or "home"
            pair = None
            if pos is not None:
                px = _safe_float(pos[0]) if len(pos) > 0 else None
                py = _safe_float(pos[1]) if len(pos) > 1 else None
                if px is not None and py is not None:
                    pair = (max(-100.0, min(100.0, px)),
                            max(-42.5, min(42.5, py)))
            if pair is not None and spawn == "pos":
                x, y = pair
                # Authoritative spots put the goalie on his goal line,
                # inside the net frame; spawn him at the frame face
                # (crease) instead of inside the netting.
                x, y, _vx, _vy, _h = _resolve_net_player(
                    x, y, 0.0, 0.0,
                    0.9 if role == "G" else PLAYER_RADIUS_FT)
            elif spawn == "center":
                x, y = (0.0, -10.0 if side == "home" else 10.0)
            else:
                x, y = _bench_gate(side, len(st.on_ice.get(side, [])))
            sk = _Skater(pid, side, role or "F", x, y)
            st.skaters[pid] = sk
            st.skater_order = None
        else:
            if side and sk.side != side and info and info.side == side:
                sk.side = side
            if role and (sk.role in (None, "F") or role == "G"):
                sk.role = role
        return sk

    def _max_strength(self, st, side):
        """Hard cap on skaters for a side: authoritative unit size from
        the last snapshot (5v5/5v4/3v3/6v5...), never above 6, and
        6 only with the goalie pulled / a 6-man snapshot."""
        auth = st.auth_strength.get(side)
        if auth is not None:
            return max(0, min(6, auth))
        return 6 if st.pulled.get(side) else 5

    def _ensure_on_ice(self, st, pid, side=None, role=None, pos=None):
        """Carrier/actor sync guarantee, capped at authoritative
        strength (Slice D1 too-many-men).

        An actor the stream says is in the play is on the ice in the
        frame even if the last skate snapshot's unit transiently
        omitted him (line changed in the sim, snapshot not yet
        emitted).  But the unit may never exceed its authoritative
        size: when it is already full, the stalest non-carrier member
        (changing off / oldest authoritative spot) is evicted to the
        bench instead of appending a 6th/7th/8th skater."""
        pid = _safe_pid(pid)
        if pid is None:
            return None
        info = self.roster.get(pid)
        if side not in ("home", "away"):
            side = info.side if info else None
        if side is None:
            # Infer from current units, else the shorter unit.
            for s in ("home", "away"):
                if pid in st.on_ice[s] or st.goalie[s] == pid:
                    side = s
                    break
            else:
                side = "home" if len(st.on_ice["home"]) <= \
                    len(st.on_ice["away"]) else "away"
        is_goalie = (role == "G" or (info and info.role == "G") or
                     st.goalie.get(side) == pid)
        sk = self._ensure_skater(st, pid, side=side,
                                 role="G" if is_goalie else role, pos=pos,
                                 spawn="pos" if pos is not None else "bench")
        if sk is None:
            return None
        side = sk.side
        if is_goalie:
            if not st.pulled[side]:
                st.goalie[side] = pid
            # A goalie is never simultaneously in the box and the net:
            # his minor is served by a skater (see _ev_penalty).
            st.penalty_box.pop(pid, None)
            st.penalty_meta.pop(pid, None)
            if sk.state == "penalty_box":
                sk.state = "goalie"
            return sk
        # A player serving a penalty does not rejoin via actor sync;
        # only expiry / PP-goal release / an authoritative unit list
        # that includes him frees him.
        if pid in st.penalty_box and st.penalty_box[pid] > st.t:
            sk.state = "penalty_box"
            return sk
        other = "away" if side == "home" else "home"
        if pid in st.on_ice[other]:
            st.on_ice[other].remove(pid)   # never on both teams
        if pid not in st.on_ice[side]:
            cap = self._max_strength(st, side)
            if cap <= 0:
                return sk
            while len(st.on_ice[side]) >= cap:
                victim = None
                victim_key = None
                for cand in st.on_ice[side]:
                    if cand == st.carrier_id or cand == pid:
                        continue
                    csk = st.skaters.get(cand)
                    if csk is None:
                        victim = cand
                        break
                    # Prefer evicting a man already leaving, then the
                    # stalest authoritative spot, then pid order.
                    key = (0 if csk.state in ("changing_off", "bench")
                           else 1, csk.auth_t, str(cand))
                    if victim_key is None or key < victim_key:
                        victim, victim_key = cand, key
                if victim is None:
                    break
                st.on_ice[side].remove(victim)
                vsk = st.skaters.get(victim)
                if vsk is not None and victim not in st.penalty_box:
                    vsk.state = "changing_off"
                    vsk.state_until = st.t + 5.0
                    vsk.tx, vsk.ty = _bench_gate(side)
            if len(st.on_ice[side]) < cap:
                st.on_ice[side].append(pid)
                # Actor is active now: a second actor sync in the
                # same play must evict a stale snapshot member, not
                # the passer who just joined.
                sk.auth_t = max(sk.auth_t, st.t)
        st.penalty_box.pop(pid, None)
        st.penalty_meta.pop(pid, None)
        if sk.state in ("changing_off", "penalty_box", "bench"):
            sk.state = "skating"
        return sk

    def _set_carrier(self, st, pid, side=None):
        pid = _safe_pid(pid)
        if pid is not None and pid in st.penalty_box and \
                st.penalty_box[pid] > st.t:
            st.carrier_id = None
            return
        st.carrier_id = pid
        if pid is None:
            return
        sk = self._ensure_on_ice(st, pid, side=side)
        if sk is not None:
            st.possession_side = sk.side

    def _cue(self, st, kind, side=None, pid=None, pos=None, label="",
             dur=3.0):
        x, y = pos if pos is not None else (st.puck_x, st.puck_y)
        x = _safe_float(x, default=0.0, lo=-120.0, hi=120.0)
        y = _safe_float(y, default=0.0, lo=-60.0, hi=60.0)
        st.cues.append(Cue(kind=str(kind)[:64], t=st.t,
                           expires=st.t + dur, side=side,
                           pid=_safe_pid(pid), x=x, y=y,
                           label=_safe_str(label) or ""))
        st.cues = [c for c in st.cues if c.expires > st.t - 30.0][-24:]

    @staticmethod
    def _profile_duration(dist, v0, cap, accel, brake):
        """Seconds for the 1-D accel/cruise/brake profile over `dist`
        starting at speed v0 (numeric, deterministic; estimate only --
        actual arrival is by proximity in _integrate_puck)."""
        if dist <= 0.05:
            return 0.05
        v, left, t, h = max(0.0, v0), dist, 0.0, 0.02
        while left > 0 and t < 12.0:
            want = cap
            if brake > 0:
                want = min(cap, math.sqrt(2.0 * brake * left) + 2.0)
            dv = want - v
            lim = (accel if dv > 0 else max(brake * 1.4, accel * 0.6)) * h
            v += max(-lim, min(lim, dv))
            left -= max(0.0, v) * h
            t += h
        return max(0.05, t)

    def _flight_params(self, kind, speed, dist, v0, min_dur):
        """(cap, accel, brake, est_duration) for a flight.

        `speed` is the call site's nominal cap; the per-kind cap is the
        hard ceiling.  min_dur is a presentation floor only: a short
        flight is stretched by scaling accel/brake/cap DOWN, never by
        the old max(min_dur, dist/speed) duration whose ease-out
        derivative peaked at 2*dist/dur (a 40 ft pass peaked at
        68 ft/s against a 34 ft/s nominal speed)."""
        cap = min(_safe_float(speed, default=24.0, lo=1.0, hi=120.0),
                  self.PUCK_SPEED_CAPS.get(kind, 24.0))
        accel = self.PUCK_ACCEL.get(kind, 160.0)
        brake = self.PUCK_BRAKE.get(kind, 100.0)
        est = self._profile_duration(dist, v0, cap, accel, brake)
        if min_dur and est < min_dur:
            f = est / min_dur
            cap = max(5.0, cap * f)
            accel *= f * f
            brake *= f * f
            est = self._profile_duration(dist, v0, cap, accel, brake)
        return cap, accel, brake, est

    def _launch_flight(self, st, kind, x1, y1, speed, min_dur=0.16,
                       arrival_carrier=None, rebound_side=None, seq=0,
                       target_pid=None, goal_mouth_side=None,
                       allow_out=False, inherit_pid=None, retries=0,
                       target_z=None):
        """Launch a flight from the puck's CURRENT position/velocity.

        Continuity is the point: position is untouched and velocity
        carries over (or inherits the carrier's skating velocity on a
        release, which is what the puck was already doing on his
        stick); the profile then accelerates smoothly to the cap."""
        x0, y0 = st.puck_x, st.puck_y
        x1 = _safe_float(x1, default=x0, lo=-130.0, hi=130.0)
        y1 = _safe_float(y1, default=y0, lo=-70.0, hi=70.0)
        if not allow_out:
            x1, y1 = clamp_boards(x1, y1, margin=0.8)
        vx, vy = st.puck_vx, st.puck_vy
        if inherit_pid is not None:
            sk = st.skaters.get(inherit_pid)
            if sk is not None and math.hypot(vx, vy) < \
                    math.hypot(sk.vx, sk.vy):
                vx, vy = sk.vx, sk.vy
        dist = math.hypot(x1 - x0, y1 - y0)
        v0 = ((x1 - x0) * vx + (y1 - y0) * vy) / dist if dist > 0 else 0.0
        cap, accel, brake, est = self._flight_params(
            kind, speed, dist, v0, min_dur)
        fl = _Flight(kind, x0, y0, x1, y1, st.t, st.t + est,
                     arrival_carrier=arrival_carrier,
                     rebound_side=rebound_side)
        fl.vx, fl.vy = vx, vy
        fl.cap, fl.accel, fl.brake = cap, accel, brake
        fl.target_pid = target_pid
        fl.goal_mouth_side = goal_mouth_side
        fl.allow_out = allow_out
        fl.deadline = st.t + est + max(0.9, 0.8 * est)
        fl.retries = retries
        fl.z1 = _safe_float(target_z, default=0.0, lo=0.0, hi=10.0) \
            if target_z is not None else {
            "shot": 2.0, "deflect": 1.6, "rebound": 1.0,
            "pass": 0.15, "scatter": 0.5}.get(kind, 0.0)
        st.flight = fl
        st.puck_mode = "flight"
        st.puck_vx, st.puck_vy = vx, vy
        return fl

    def _retarget_flight(self, st, x1, y1, kind=None, speed=None,
                         target_pid=None, goal_mouth_side=None,
                         allow_out=False, arrival_carrier=None,
                         target_z=None):
        """Aim the live flight at a new target.  Only the target (and
        profile limits) change; puck position/velocity are untouched,
        so a late outcome cannot jump the puck sideways."""
        x1 = _safe_float(x1, default=st.puck_x, lo=-130.0, hi=130.0)
        y1 = _safe_float(y1, default=st.puck_y, lo=-70.0, hi=70.0)
        fl = st.flight
        if fl is None:
            return self._launch_flight(
                st, kind or "settle", x1, y1, speed or self.SETTLE_SPEED,
                arrival_carrier=arrival_carrier, target_pid=target_pid,
                goal_mouth_side=goal_mouth_side, allow_out=allow_out,
                target_z=target_z)
        if kind is not None:
            fl.kind = kind
        if not allow_out:
            x1, y1 = clamp_boards(x1, y1, margin=0.8)
        fl.x1, fl.y1 = x1, y1
        fl.target_pid = target_pid
        fl.goal_mouth_side = goal_mouth_side
        fl.allow_out = allow_out
        if target_z is not None:
            fl.z1 = _safe_float(target_z, default=0.0, lo=0.0, hi=10.0)
        if arrival_carrier is not None:
            fl.arrival_carrier = arrival_carrier
        dist = math.hypot(x1 - st.puck_x, y1 - st.puck_y)
        v0 = ((x1 - st.puck_x) * fl.vx + (y1 - st.puck_y) * fl.vy) / dist \
            if dist > 0 else 0.0
        fl.cap, fl.accel, fl.brake, est = self._flight_params(
            fl.kind, speed or self.PUCK_SPEED_CAPS.get(fl.kind, 24.0),
            dist, v0, 0.0)
        fl.t1 = st.t + est
        fl.deadline = st.t + est + max(0.9, 0.8 * est)
        return fl

    def _enter_carrier(self, st, pid):
        """Puck on pid's stick, if it is actually close enough to hold.
        Initializes the smoothed stick offset from the real gap, so
        entering carrier mode never snaps the puck.  Returns success."""
        sk = st.skaters.get(pid) if pid is not None else None
        if sk is None:
            return False
        ox, oy = st.puck_x - sk.x, st.puck_y - sk.y
        if math.hypot(ox, oy) > self.CARRIER_ENTER_FT:
            return False
        st.puck_off_x, st.puck_off_y = ox, oy
        st.carrier_id = pid
        st.possession_side = sk.side
        st.flight = None
        st.puck_mode = "carrier"
        return True

    def _reconcile_carrier(self, st, pid, side=None):
        """Authoritative carrier sync without a snap: held if close,
        otherwise a settle flight tracking him to his stick."""
        if pid is None:
            return False
        sk = self._ensure_on_ice(st, pid, side=side)
        if sk is None:
            return False
        st.pending_freeze = None
        st.carrier_id = pid
        st.possession_side = sk.side
        if st.flight is not None:
            if st.flight.kind == "settle":
                self._retarget_flight(st, sk.x, sk.y, target_pid=pid,
                                      arrival_carrier=pid)
            return True      # a live pass/shot already explains the gap
        if self._enter_carrier(st, pid):
            return True
        self._launch_flight(st, "settle", sk.x, sk.y, self.SETTLE_SPEED,
                            min_dur=0.2, arrival_carrier=pid,
                            target_pid=pid)
        return True

    def _peek_next(self, idx, types, window=4.0):
        """Next recorded event of `types` within window (recorded replay
        aim; stops at any other puck-touch event)."""
        if idx is None:
            return None
        t0 = self._sorted[idx].t if idx < len(self._sorted) else 0.0
        for r in self._sorted[idx + 1:]:
            if r.t > t0 + window:
                return None
            if r.type in types:
                return r
            if r.type in _PUCK_TOUCH_TYPES:
                return None
        return None

    @staticmethod
    def _apply_scores(st, data):
        """Scoreboard is monotonic: a duplicate/corrupt event or a
        stale authoritative snapshot never moves it backwards."""
        hs = _safe_int(data.get("home_score"), lo=0, hi=99)
        aws = _safe_int(data.get("away_score"), lo=0, hi=99)
        if hs is not None:
            st.home_score = max(st.home_score, hs)
        if aws is not None:
            st.away_score = max(st.away_score, aws)

    def _apply_event(self, st, rec, idx):
        data = rec.data if isinstance(rec.data, dict) else {}
        et = rec.type
        st.last_type, st.last_seq, st.last_key = et, rec.seq, rec.key
        period = _safe_period(data.get("period"))
        if period is not None:
            st.period = max(st.period, period)
        clock = _safe_clock(data.get("clock"))
        if clock is not None:
            st.clock = clock
            st.clock_t = st.t
        if et != "goal":
            # A goal's score lands with the puck (see _apply_outcome),
            # not when the recorded event is first reached.
            self._apply_scores(st, data)
        handler = getattr(self, "_ev_" + et, None)
        if handler is not None:
            handler(st, rec, idx)
        elif et in _OUTCOME_TYPES:
            self._apply_outcome(st, rec, idx)
        elif et == "injury":
            self._ev_injury(st, rec, idx)
        else:
            # Narrative/unknown events never invent motion; cue only.
            if data.get("text") or et in ("milestone", "coach_order",
                                          "tactics_change", "controversy",
                                          "timeout"):
                self._cue(st, et, side=self._event_side(data),
                          pid=data.get("player"),
                          label=_safe_str(data.get("text")) or et, dur=4.0)

    # -- individual events --------------------------------------------------
    def _ev_game_start(self, st, rec, idx):
        home = _safe_str(rec.data.get("home_team"), limit=200)
        away = _safe_str(rec.data.get("away_team"), limit=200)
        if home:
            self.home_name = home
        if away:
            self.away_name = away
        self._cue(st, "game_start", label="Game start", dur=4.0)

    def _release_box(self, st, pid, to_bench=True):
        was_boxed = pid in st.penalty_box
        st.penalty_box.pop(pid, None)
        meta = st.penalty_meta.pop(pid, None)
        if was_boxed and meta is not None:
            side = meta[2]
            auth = st.auth_strength.get(side)
            cap = 6 if st.pulled.get(side) else 5
            if auth is not None and pid not in st.on_ice[side] \
                    and auth < cap:
                st.auth_strength[side] = auth + 1
        sk = st.skaters.get(pid)
        if sk is not None and sk.state == "penalty_box":
            sk.state = "bench" if to_bench else "skating"
            sk.tx, sk.ty = _bench_gate(sk.side)
        return sk

    def _ev_period_start(self, st, rec, idx):
        # Penalty carryover: the box (and its expiry) survives the
        # intermission.  Clearing it here stranded the skater in
        # penalty_box state forever with no expiry to release him
        # (Slice C9).  Only already-expired / orphan box states clear.
        for pid in [p for p, exp in st.penalty_box.items()
                    if exp <= st.t]:
            self._release_box(st, pid)
        for pid, sk in list(st.skaters.items()):
            if sk.state == "penalty_box" and pid not in st.penalty_box:
                sk.state = "bench"
                sk.tx, sk.ty = _bench_gate(sk.side)
        # Goalies return for a new period; a re-pull is a new event.
        for side in ("home", "away"):
            st.pulled[side] = False
        st.goal_return_pending.clear()
        st.carrier_id = None
        st.possession_side = None
        st.flight = None
        st.pending_outcome = None
        st.pending_freeze = None
        st.puck_mode = "dead"
        st.puck_x, st.puck_y = 0.0, 0.0     # stoppage reset (allowed)
        st.puck_vx = st.puck_vy = 0.0
        self._cue(st, "period_start", label="Period %d" % st.period, dur=4.0)

    def _ev_period_end(self, st, rec, idx):
        st.carrier_id = None
        st.flight = None
        st.puck_mode = "dead"      # drifts to a stop; next period re-spots
        self._cue(st, "period_end", label="End of period", dur=4.0)

    def _ev_game_end(self, st, rec, idx):
        st.carrier_id = None
        st.flight = None
        st.puck_mode = "dead"      # drifts to a stop where it lies
        self._cue(st, "game_end", side=self.side_of_team(rec.data.get("winner")),
                  label="Final", dur=6.0)

    def _ev_skate(self, st, rec, idx):
        data = rec.data
        positions = data.get("positions")
        auth = {}
        if isinstance(positions, dict):
            for pid, pos in positions.items():
                spid, pair = _safe_pid(pid), _safe_pair(pos)
                if spid is not None and pair is not None:
                    auth[spid] = clamp_boards(
                        *sim_to_center(pair[0], pair[1]), margin=1.0)
        first = not st.seen_skate
        st.seen_skate = True
        carrier = _safe_pid(data.get("possession_player"))
        solo = st.t < st.solo_until
        # Authoritative units: deduped, capped at 6, goalies removed,
        # a pid never on both teams (roster side wins, else home).
        new_units = {}
        unit_present = {}
        for side, key in (("home", "on_ice_home"), ("away", "on_ice_away")):
            ids = data.get(key)
            unit_present[side] = isinstance(ids, (list, tuple))
            if not unit_present[side] or solo:
                new_units[side] = list(st.on_ice[side])
                continue
            unit = []
            for raw in ids:
                pid = _safe_pid(raw)
                if pid is None or pid in unit:
                    continue
                info = self.roster.get(pid)
                if (info and info.role == "G") or \
                        st.goalie.get(side) == pid:
                    continue        # goalie, not a skater-unit member
                unit.append(pid)
                if len(unit) >= 6:
                    break
            new_units[side] = unit
        for pid in list(new_units["home"]):
            if pid in new_units["away"]:
                info = self.roster.get(pid)
                keep = info.side if info and info.side in (
                    "home", "away") else "home"
                drop = "away" if keep == "home" else "home"
                if pid in new_units[drop]:
                    new_units[drop].remove(pid)
        if not solo:
            for side in ("home", "away"):
                if unit_present[side] and new_units[side]:
                    st.auth_strength[side] = len(new_units[side])
        # Goalies: in `positions` but not in either skater unit.
        # Reconcile the pulled flag from the authoritative snapshot
        # (Slice C8): 6 skaters means the net is empty even if the
        # pull event was dropped; a goalie back in positions with
        # <=5 skaters means he returned even if goalie_back was lost.
        skater_ids = set(new_units["home"]) | set(new_units["away"])
        goalie_candidates = {}
        for pid, (x, y) in auth.items():
            if pid in skater_ids:
                continue
            info = self.roster.get(pid)
            side = (info.side if info and info.side else
                    ("home" if x < 0 else "away"))
            if info and info.role not in (None, "G") and \
                    pid != st.goalie.get(side):
                continue  # a skater transiently missing from the unit list
            goalie_candidates[side] = pid
        for side in ("home", "away"):
            if solo:
                pass
            elif len(new_units[side]) >= 6:
                st.pulled[side] = True
            elif side in goalie_candidates:
                st.pulled[side] = False
                st.goal_return_pending.discard(side)
            elif st.pulled[side] and \
                    side in st.goal_return_pending and \
                    unit_present[side] and len(new_units[side]) <= 5:
                st.pulled[side] = False
                st.goal_return_pending.discard(side)
            pid = goalie_candidates.get(side)
            if pid is not None:
                if not st.pulled[side]:
                    st.goalie[side] = pid
                gsk = self._ensure_skater(
                    st, pid, side=side, role="G", pos=auth[pid],
                    spawn="pos" if first else "bench")
                if gsk is not None and not st.pulled[side] and \
                        gsk.state in ("changing_off", "bench",
                                      "penalty_box"):
                    gsk.state = "goalie"
                    gsk.tx, gsk.ty = auth[pid]
        # Line changes: diff authoritative units.
        if not solo:
            for side in ("home", "away"):
                old, new = st.on_ice[side], new_units[side]
                for pid in old:
                    if pid not in new and pid != carrier:
                        sk = st.skaters.get(pid)
                        if sk is not None and pid not in st.penalty_box:
                            sk.state = "changing_off"
                            sk.state_until = st.t + 5.0
                            sk.tx, sk.ty = _bench_gate(side)
                for slot, pid in enumerate(new):
                    if pid not in old:
                        # Carrier spawns at his authoritative spot if
                        # he is new.  Everyone else hops the boards --
                        # but only a skater who was not framed (new
                        # record, or fully on the bench) appears at
                        # the gate.  A visible body NEVER teleports
                        # to the gate, however close he is (Slice D9:
                        # the old <12 ft snap jumped framed skaters
                        # up to ~12 ft in one tick); he skates in
                        # from where he is.
                        spawn = "pos" if (first or pid == carrier) \
                            else "bench"
                        existed = pid in st.skaters
                        sk = self._ensure_skater(
                            st, pid, side=side, pos=auth.get(pid),
                            spawn=spawn)
                        if sk is not None and spawn == "bench":
                            if not existed or sk.state == "bench":
                                sk.x, sk.y = _bench_gate(side, slot)
                                sk.vx = sk.vy = 0.0
                            self._release_box(st, pid, to_bench=False)
                            sk.state = "changing_on"
                            sk.state_until = st.t + 6.0
                    elif pid in st.penalty_box:
                        # Authoritative unit includes him: he is back.
                        self._release_box(st, pid, to_bench=False)
                        sk = st.skaters.get(pid)
                        if sk is not None and sk.state == "bench":
                            sk.state = "skating"
                st.on_ice[side] = list(new)
        # Authoritative targets/jobs/phases.
        jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) \
            else {}
        for pid, (x, y) in auth.items():
            side = ("home" if pid in new_units["home"] else
                    "away" if pid in new_units["away"] else None)
            sk = self._ensure_skater(st, pid, side=side, pos=(x, y),
                                     spawn="pos" if first else "bench")
            if sk is None:
                continue
            if first:
                # First snapshot spots everyone; keep bodies out of the
                # net frame (goalie auth spot is the goal-line centre).
                sk.x, sk.y, _vx, _vy, _h = _resolve_net_player(
                    x, y, 0.0, 0.0,
                    0.9 if sk.role == "G" else PLAYER_RADIUS_FT)
            sk.auth_x, sk.auth_y, sk.auth_t = x, y, st.t
            if sk.state not in ("changing_off", "bench", "penalty_box"):
                sk.tx, sk.ty = x, y
            if pid in jobs:
                sk.job = _safe_str(jobs[pid], limit=64) or ""
            if sk.state == "changing_on" and \
                    math.hypot(sk.x - x, sk.y - y) < 6.0:
                sk.state = "skating"
        phases = data.get("phases") \
            if isinstance(data.get("phases"), dict) else {}
        for team_name, phase in phases.items():
            side = self.side_of_team(team_name)
            if side:
                st.phases[side] = _safe_str(phase, limit=64) or ""
        # Puck + carrier (authoritative).
        puck_pair = _safe_pair(data.get("puck"))
        puck_pos = clamp_boards(*sim_to_center(*puck_pair), margin=0.8) \
            if puck_pair else None
        if carrier is not None:
            self._set_carrier(st, carrier)
            if first:
                # Initial placement only: the stream's first snapshot
                # spots everyone, puck included.
                if puck_pos is not None:
                    st.puck_x, st.puck_y = puck_pos
                    st.puck_vx = st.puck_vy = 0.0
                self._enter_carrier(st, carrier)
            elif st.puck_mode != "faceoff":
                # Held if on his stick; otherwise the puck travels to
                # him (settle flight tracking the carrier) -- the old
                # code snapped it up to 7 ft onto the stick.
                self._reconcile_carrier(st, carrier)
        else:
            if st.flight is None and st.puck_mode in (
                    "carrier", "dead", "loose"):
                st.carrier_id = None
                if puck_pos is not None:
                    # Loose reconciliation: target updates, velocity is
                    # accel-capped toward it in _integrate_puck, so a
                    # far authoritative spot is skated to, not jumped to.
                    st.puck_mode = "loose"
                    st.loose_tx, st.loose_ty = puck_pos
            elif st.flight is None:
                st.carrier_id = None

    def _ev_pass(self, st, rec, idx):
        data = rec.data
        passer = _safe_pid(data.get("passer"))
        receiver = _safe_pid(data.get("receiver"))
        interceptor = _safe_pid(data.get("interceptor"))
        completed = bool(data.get("completed", True))
        side = self.side_of_team(data.get("attacking_team"))
        if passer is not None:
            self._ensure_on_ice(st, passer, side=side)
        target_pid = receiver if completed else (interceptor or receiver)
        rp = _safe_pair(data.get("receiver_pos"))
        if completed and rp:
            tx, ty = sim_to_center(rp[0], rp[1])
        else:
            isk = st.skaters.get(target_pid)
            if isk is not None:
                tx, ty = isk.x, isk.y
            elif rp:
                tx, ty = sim_to_center(rp[0], rp[1])
            else:
                tx, ty = st.puck_x, st.puck_y
        if target_pid is not None:
            tsk = self._ensure_on_ice(st, target_pid)
            if tsk is not None and completed:
                tsk.tx, tsk.ty = tx, ty
                tsk.auth_x, tsk.auth_y, tsk.auth_t = tx, ty, st.t
                tsk.state = "receiving"
                tsk.state_until = st.t + 3.0
        st.carrier_id = None
        st.pending_outcome = None
        st.pending_freeze = None
        st.pending_carrier = None
        # From the puck's current spot (no snap to the passer), tracking
        # the receiver so it arrives on his stick wherever he has skated.
        self._launch_flight(st, "pass", tx, ty, self.PASS_SPEED,
                            min_dur=0.22, arrival_carrier=target_pid,
                            target_pid=target_pid, inherit_pid=passer)
        self._cue(st, "pass" if completed else "interception", side=side,
                  pid=target_pid, pos=(tx, ty), dur=1.5)

    def _shot_target(self, st, rec, outcome):
        data = rec.data
        side = self.side_of_team(data.get("attacking_team")) or \
            self._event_side(data) or "home"
        anx = _net_x(side, attacking=True)
        d = _attack_dir(side)
        otype = outcome.type if outcome is not None else None
        if otype == "goal":
            return side, (anx + 0.8 * d,
                          1.1 * _stable_sign("goal", rec.key))
        if otype == "save":
            gpid = outcome.data.get("goalie") or st.goalie[
                "away" if side == "home" else "home"]
            gsk = st.skaters.get(gpid)
            if gsk is not None:
                return side, (gsk.x, gsk.y)
            return side, (anx - 2.0 * d, 0.0)
        if otype == "blocked_shot":
            bsk = st.skaters.get(outcome.data.get("blocker"))
            if bsk is not None:
                return side, (bsk.x, bsk.y)
            return side, ((st.puck_x + anx) / 2.0, st.puck_y / 2.0)
        if otype == "missed_shot":
            return side, (anx + 6.0 * d,
                          6.5 * _stable_sign("miss", rec.key))
        return side, (anx, 0.0)

    @staticmethod
    def _explicit_over_glass(data):
        """True only when the event itself says the puck left the rink.
        The sim stream has no such field today, so misses hit the
        boards and rim; if it ever emits one, honour it."""
        for key in ("over_glass", "out_of_play", "into_stands", "glass"):
            if data.get(key):
                return True
        return str(data.get("result") or data.get("outcome") or
                   "").lower() in ("over_glass", "out_of_play",
                                   "into_stands")

    def _ev_shot(self, st, rec, idx):
        data = rec.data
        shooter = _safe_pid(data.get("shooter"))
        side = self.side_of_team(data.get("attacking_team"))
        sp = _safe_pair(data.get("shooter_pos"))
        if shooter is not None:
            sk = self._ensure_on_ice(st, shooter, side=side)
            if sk is not None and sp:
                sx, sy = sim_to_center(sp[0], sp[1])
                sk.tx, sk.ty = sx, sy
                sk.auth_x, sk.auth_y, sk.auth_t = sx, sy, st.t
                sk.state = "shooting"
                sk.state_until = st.t + 2.0
                # No snap to the shooter's spot: the shot launches from
                # wherever the puck actually is and travels.
            self._set_carrier(st, shooter, side=side)
        st.pending_freeze = None
        st.pending_carrier = None
        outcome = self._peek_next(idx, _OUTCOME_TYPES, window=4.0)
        side, (tx, ty) = self._shot_target(st, rec, outcome)
        st.carrier_id = shooter
        st.possession_side = side
        target_pid = None
        mouth = None
        allow_out = False
        if outcome is not None:
            if outcome.type == "goal":
                mouth = side
            elif outcome.type == "save":
                target_pid = _safe_pid(outcome.data.get("goalie"))
            elif outcome.type == "blocked_shot":
                target_pid = _safe_pid(outcome.data.get("blocker"))
            elif outcome.type == "missed_shot" and \
                    self._explicit_over_glass(outcome.data):
                allow_out = True
                tx = _net_x(side) + 14.0 * _attack_dir(side)
        self._launch_flight(
            st, "shot", tx, ty, self.SHOT_SPEED, min_dur=0.16,
            target_pid=target_pid, goal_mouth_side=mouth,
            allow_out=allow_out, inherit_pid=shooter,
            target_z=5.0 if allow_out else
            1.6 if mouth else 2.0)
        self._cue(st, "shot", side=side, pid=shooter, dur=1.5)

    def _release_pp_minor(self, st, scoring_side, strength=None):
        """A power-play goal ends the earliest minor on the defending
        side (one per goal; majors and coincidental minors stay).
        A double minor loses its first two minutes instead."""
        def_side = "away" if scoring_side == "home" else "home"
        if strength in ("pp", "ev", "sh", "en"):
            power_play = strength == "pp"   # the game says so itself
        else:
            power_play = (len(st.on_ice[scoring_side])
                          > len(st.on_ice[def_side]))
        if not power_play:
            return
        candidates = []
        for pid, exp in st.penalty_box.items():
            start, minutes, side = st.penalty_meta.get(
                pid, (0.0, 2.0, def_side))
            if side == def_side and minutes <= 4.0 and exp > st.t:
                candidates.append((exp, str(pid), pid, minutes))
        if not candidates:
            return
        candidates.sort()
        exp, _s, pid, minutes = candidates[0]
        if minutes > 2.0 and exp - st.t > 120.0:
            st.penalty_box[pid] = exp - 120.0
            st.penalty_meta[pid] = (st.t, 2.0, def_side)
            sk = st.skaters.get(pid)
            if sk is not None:
                sk.state_until = exp - 120.0
        else:
            self._release_box(st, pid)

    def _apply_outcome(self, st, rec, idx, from_flight=False, retries=0):
        """goal/save/blocked_shot/missed_shot (possibly at flight landing).

        Continuity rule: the outcome is applied where the puck IS.  If
        the puck has not reached the impact point yet (outcome arrived
        mid-flight, no preceding `shot`, presentation drift), the flight
        is retargeted / a reconciliation shot is launched and the
        outcome lands with the puck -- it is never snapped to the net,
        blocker or shooter spot.  Non-goal cues announce at event
        time; a goal's cue and score land with the puck, so the
        banner never spoils a shot still in flight."""
        data = rec.data
        et = rec.type
        shooter = _safe_pid(data.get("shooter"))
        side = (self.side_of_team(data.get("scoring_team")) or
                self.side_of_team(data.get("attacking_team")))
        if side is None and et == "save":
            info = self.roster.get(shooter)
            side = info.side if info and info.side else None
            if side is None:
                def_side = self.side_of_team(data.get("defending_team"))
                side = ("away" if def_side == "home" else
                        "home" if def_side == "away" else None)
        if side is None:
            side = self._event_side(data) or "home"
        d = _attack_dir(side)
        def_side = "away" if side == "home" else "home"
        if et == "goal":
            # Duplicate-goal guard: two goal events within 2 s with
            # no intervening faceoff (which clears last_goal) are one
            # goal replayed -- one cue, one score, no second flight.
            # The same record re-applied at flight landing passes.
            if st.last_goal is not None and \
                    rec.key != st.last_goal[2] and \
                    0.0 <= rec.t - st.last_goal[0] < 2.0:
                return
            if not from_flight:
                st.last_goal = (rec.t, side, rec.key)
        if shooter is not None:
            self._ensure_on_ice(st, shooter, side=side)
        # Impact point the puck must reach for this outcome.
        target_pid = None
        mouth = None
        allow_out = False
        if et == "goal":
            tx, ty = _net_x(side) + 0.8 * d, \
                1.1 * _stable_sign("goal", rec.key)
            mouth = side
        elif et == "save":
            target_pid = _safe_pid(data.get("goalie")) or st.goalie[def_side]
            gsk = st.skaters.get(target_pid)
            tx, ty = (gsk.x, gsk.y) if gsk is not None else \
                (_net_x(side) - 2.0 * d, 0.0)
        elif et == "blocked_shot":
            target_pid = _safe_pid(data.get("blocker"))
            bsk = st.skaters.get(target_pid)
            tx, ty = (bsk.x, bsk.y) if bsk is not None else \
                ((st.puck_x + _net_x(side)) / 2.0, st.puck_y / 2.0)
        else:  # missed_shot: wide of the net, into the end boards
            if self._explicit_over_glass(data):
                allow_out = True
                tx, ty = _net_x(side) + 14.0 * d, \
                    10.0 * _stable_sign("miss", rec.key)
            else:
                tx, ty = _net_x(side) + 6.0 * d, \
                    6.5 * _stable_sign("miss", rec.key)
        dist = math.hypot(tx - st.puck_x, ty - st.puck_y)
        if et == "goal":
            at_impact = _net_sign_at(st.puck_x, st.puck_y) == d or \
                (st.puck_x * d >= GOAL_X_FT - 1.5 and abs(st.puck_y) <= 3.5)
        elif et == "missed_shot" and allow_out:
            at_impact = abs(st.puck_x) >= HALF_LENGTH_FT - 1.0
        elif et == "missed_shot":
            at_impact = dist <= 2.75 or (st.puck_x * d >= GOAL_X_FT
                                         and abs(st.puck_y) >= 3.5)
        else:
            at_impact = dist <= 2.75
        cue_kind = {"goal": "goal", "save": "save",
                    "blocked_shot": "block", "missed_shot": "miss"}[et]
        cue_side = def_side if et in ("save", "blocked_shot") else side
        cue_pid = {"goal": shooter, "save": data.get("goalie"),
                   "blocked_shot": data.get("blocker"),
                   "missed_shot": shooter}[et]
        if not at_impact and dist > 4.0 and retries < 2:
            # Puck still has to travel: retarget the live flight or
            # launch a reconciliation shot from where the puck is.
            if et != "goal" and rec.key not in st.cued_keys:
                st.cued_keys.add(rec.key)
                self._cue(st, cue_kind, side=cue_side, pid=cue_pid,
                          label=cue_kind.title(), dur=3.0)
            if et != "goal":
                self._apply_scores(st, data)
            st.carrier_id = None
            st.possession_side = cue_side if et in (
                "save", "blocked_shot") else side
            if st.flight is not None:
                fl = self._retarget_flight(
                    st, tx, ty, kind="shot", speed=self.SHOT_SPEED,
                    target_pid=target_pid, goal_mouth_side=mouth,
                    allow_out=allow_out,
                    target_z=5.0 if allow_out else
                    1.6 if mouth else 2.0)
                fl.arrival_carrier = None
                fl.rebound_side = None
                fl.retries = retries + 1
            else:
                self._launch_flight(
                    st, "shot", tx, ty, self.SHOT_SPEED, min_dur=0.16,
                    target_pid=target_pid, goal_mouth_side=mouth,
                    allow_out=allow_out, inherit_pid=shooter,
                    retries=retries + 1,
                    target_z=5.0 if allow_out else
                    1.6 if mouth else 2.0)
            st.pending_outcome = rec
            return
        # Final application, at the puck's actual position.
        self._apply_scores(st, data)
        st.flight = None
        st.carrier_id = None
        if rec.key not in st.cued_keys:
            st.cued_keys.add(rec.key)
            self._cue(st, cue_kind, side=cue_side, pid=cue_pid,
                      pos=(st.puck_x, st.puck_y),
                      label="Goal" if et == "goal" else cue_kind.title(),
                      dur=5.0 if et == "goal" else 3.0)
        if et == "goal":
            st.puck_mode = "dead"
            st.possession_side = side
            st.celebration_until = st.t + 4.0
            st.celebration_side = side
            self._release_pp_minor(
                st, side, _safe_str(data.get("strength"), limit=8))
            for s in ("home", "away"):
                if st.pulled[s]:
                    # Empty-net / delayed-extra-attacker goal: the
                    # goalie returns at the ensuing faceoff even if
                    # goalie_back never arrives.
                    st.goal_return_pending.add(s)
            if _net_sign_at(st.puck_x, st.puck_y) == d:
                st.puck_vx *= 0.2     # netting kills it, in place
                st.puck_vy *= 0.2
            elif dist > 0.3:
                # Slide the last feet into the mouth and settle there.
                v = min(24.0, max(8.0, dist * 8.0))
                st.puck_vx = (tx - st.puck_x) / dist * v
                st.puck_vy = (ty - st.puck_y) / dist * v
        elif et == "save":
            goalie = _safe_pid(data.get("goalie"))
            if goalie is not None:
                gsk = self._ensure_on_ice(st, goalie, side=def_side,
                                          role="G")
                if gsk is not None:
                    gsk.state = "goalie_save"
                    gsk.state_until = st.t + 1.2
            st.possession_side = def_side
            # Rebound unless the puck is covered (freeze/faceoff next).
            nxt = self._peek_next(idx, {"goalie_freeze", "faceoff"},
                                  window=3.0) if idx is not None else None
            if nxt is None:
                self._launch_rebound(st, rec, side)
            else:
                st.puck_mode = "dead"   # smothered where it lies
                st.puck_vx *= 0.25
                st.puck_vy *= 0.25
        elif et == "blocked_shot":
            blocker = _safe_pid(data.get("blocker"))
            block_side = self.side_of_team(data.get("defending_team")) \
                or def_side
            if blocker is not None:
                bsk = self._ensure_on_ice(st, blocker, side=block_side)
                if bsk is not None:
                    bsk.state = "blocking"
                    bsk.state_until = st.t + 1.0
                    # No snap onto the blocker: deflect from here.
            st.possession_side = block_side
            tx = st.puck_x - 12.0 * d
            ty = st.puck_y + 14.0 * _stable_sign("block", rec.key)
            self._launch_flight(st, "deflect", tx, ty, self.LOOSE_SPEED,
                                min_dur=0.26)
        elif et == "missed_shot":
            st.possession_side = side
            if allow_out:
                st.puck_mode = "dead"   # in the stands; stoppage follows
                st.puck_vx *= 0.15
                st.puck_vy *= 0.15
            else:
                # Rim around the end boards / corner, staying in play.
                tx = _net_x(side) + 8.0 * d
                ty = 16.0 * _stable_sign("missloose", rec.key)
                self._launch_flight(st, "scatter", tx, ty,
                                    self.LOOSE_SPEED, min_dur=0.26)

    def _launch_rebound(self, st, rec, attacking_side):
        d = _attack_dir(attacking_side)
        anx = _net_x(attacking_side, attacking=True)
        tx = anx - 14.0 * d
        ty = 24.5 * _stable_sign("rebound", rec.key)
        self._launch_flight(st, "rebound", tx, ty, self.LOOSE_SPEED,
                            min_dur=0.3)
        self._cue(st, "rebound", side=attacking_side, pos=(tx, ty),
                  label="Rebound", dur=2.0)

    def _ev_goal(self, st, rec, idx):
        self._apply_outcome(st, rec, idx)

    def _ev_save(self, st, rec, idx):
        self._apply_outcome(st, rec, idx)

    def _ev_blocked_shot(self, st, rec, idx):
        self._apply_outcome(st, rec, idx)

    def _ev_missed_shot(self, st, rec, idx):
        self._apply_outcome(st, rec, idx)

    def _ev_rebound(self, st, rec, idx):
        """Explicit rebound event if the sim ever emits one:
        {player?, team/attacking_team?, puck_spot? (sim coords)}."""
        data = rec.data
        side = self._event_side(data) or st.possession_side or "home"
        spot = _safe_pair(data.get("puck_spot")) or _safe_pair(data.get("rebound_pos"))
        if spot:
            tx, ty = sim_to_center(spot[0], spot[1])
            self._launch_flight(st, "rebound", tx, ty, self.LOOSE_SPEED,
                                min_dur=0.26,
                                arrival_carrier=_safe_pid(data.get("player")),
                                target_pid=_safe_pid(data.get("player")))
        else:
            self._launch_rebound(st, rec, side)
        if data.get("player") is not None:
            self._ensure_on_ice(st, data["player"], side=side)

    def _ev_hit(self, st, rec, idx):
        data = rec.data
        hitter = _safe_pid(data.get("hitting_player"))
        target = _safe_pid(data.get("target_player"))
        hsk = self._ensure_on_ice(st, hitter)
        tsk = self._ensure_on_ice(st, target)
        if hsk is not None and tsk is not None:
            hsk.tx, hsk.ty = tsk.x, tsk.y
            hsk.state = "hitting"
            hsk.state_until = st.t + 0.8
            big = data.get("impact") == "big" or \
                data.get("result") == "turnover_caused"
            if big:
                # Knockdown: velocity impulse away from the hitter, then
                # he stays down briefly (deceleration in _integrate).
                dx, dy = tsk.x - hsk.x, tsk.y - hsk.y
                dist = math.hypot(dx, dy) or 1.0
                # Impulse scales with shared hitting-model magnitude
                # from the PBP record (bounded; 1.0 = old 9 ft/s).
                _mag = _safe_float(data.get("magnitude"), default=1.0)
                _imp = 9.0 * max(0.55, min(1.7, _mag))
                tsk.ix += dx / dist * _imp
                tsk.iy += dy / dist * _imp
                tsk.state = "knocked_down"
                tsk.state_until = st.t + 1.4
            self._cue(st, "hit", side=hsk.side, pid=hitter,
                      pos=(tsk.x, tsk.y), label="Hit", dur=2.0)
        if data.get("result") == "turnover_caused" and hitter is not None:
            # Held if it is on his stick, else it travels to him.
            self._reconcile_carrier(st, hitter)
        if data.get("result") == "injury_caused" and target is not None:
            self._apply_injury(st, target)

    def _apply_injury(self, st, pid):
        """Victim leaves the play: not carrier, off the unit, headed
        to the bench.  A later authoritative unit that includes him
        (he shook it off) re-adds him smoothly from where he is."""
        pid = _safe_pid(pid)
        if pid is None:
            return
        sk = st.skaters.get(pid)
        if st.carrier_id == pid:
            st.carrier_id = None
            if st.flight is None and st.puck_mode == "carrier":
                st.puck_mode = "loose"
                st.loose_tx, st.loose_ty = st.puck_x, st.puck_y
        if sk is not None:
            if pid in st.on_ice[sk.side]:
                st.on_ice[sk.side].remove(pid)
            if pid not in st.penalty_box:
                sk.state = "injured"
                sk.state_until = st.t + 6.0
                sk.tx, sk.ty = _bench_gate(sk.side)

    def _ev_injury(self, st, rec, idx):
        pid = _safe_pid(rec.data.get("player"))
        self._apply_injury(st, pid)
        self._cue(st, "injury", side=self._event_side(rec.data),
                  pid=pid, label=_safe_str(rec.data.get("text"))
                  or "Injury", dur=4.0)

    def _ev_battle(self, st, rec, idx):
        data = rec.data
        spot = _safe_pair(data.get("puck_spot"))
        sx, sy = sim_to_center(spot[0], spot[1]) if spot else \
            (st.puck_x, st.puck_y)
        for key in ("player_a", "player_b"):
            sk = self._ensure_on_ice(st, data.get(key))
            if sk is not None:
                sk.tx, sk.ty = sx, sy
                sk.auth_x, sk.auth_y, sk.auth_t = sx, sy, st.t
                sk.state = "battle"
                sk.state_until = st.t + 1.2
        st.pending_freeze = None
        # The puck travels to the battle spot (retarget a live flight
        # rather than cancelling it and flipping loose velocity).
        sx, sy = clamp_boards(sx, sy, margin=0.8)
        if math.hypot(sx - st.puck_x, sy - st.puck_y) <= 1.0:
            st.flight = None
            st.puck_mode = "loose"
            st.loose_tx, st.loose_ty = sx, sy
        elif st.flight is not None:
            fl = self._retarget_flight(st, sx, sy, kind="scatter",
                                       speed=self.LOOSE_SPEED)
            fl.arrival_carrier = None
            fl.rebound_side = None
            st.pending_outcome = None
        else:
            self._launch_flight(st, "scatter", sx, sy, self.LOOSE_SPEED,
                                min_dur=0.22)
        winner = _safe_pid(data.get("winner"))
        if winner is not None:
            self._ensure_on_ice(
                st, winner,
                side=self.side_of_team(data.get("winner_team")))
            st.pending_carrier = (winner, st.t + 0.5)
        self._cue(st, "battle", side=self.side_of_team(
            data.get("winner_team")), pid=winner, pos=(sx, sy), dur=2.0)

    def _faceoff_slots(self, st, side, dot):
        dx, dy = dot
        d = _attack_dir(side)
        own_net = _net_x(side, attacking=False)
        back = 24.0 if own_net < dx else -24.0
        return {
            "C": (dx - 2.0 * d, dy),
            "LW": (dx - 1.0 * d, dy - 9.0),
            "RW": (dx - 1.0 * d, dy + 9.0),
            "LD": (dx + back, -12.5),
            "RD": (dx + back, 12.5),
            "XF": (dx + 18.0 * d, 0.0),
            "F": (dx - 6.0 * d, dy + 14.0),
            "D": (dx + back, 0.0),
        }

    def _ev_faceoff(self, st, rec, idx):
        data = rec.data
        winner_side = self.side_of_team(data.get("winner_team"))
        fx = _safe_float(data.get("faceoff_x"), lo=-60.0, hi=260.0)
        fy = _safe_float(data.get("faceoff_y"), lo=-60.0, hi=145.0)
        if fx is not None and fy is not None:
            dot = sim_to_center(fx, fy)
        else:
            zone = _safe_str(data.get("zone"), limit=64) or "neutral_zone"
            if zone == "offensive_zone" and winner_side:
                dot = (_net_x(winner_side) - 20 * _attack_dir(winner_side),
                       END_FACEOFF_Y_FT * _stable_sign("fo", rec.key))
            elif zone == "defensive_zone" and winner_side:
                dot = (_net_x(winner_side, attacking=False) +
                       20 * _attack_dir(winner_side),
                       END_FACEOFF_Y_FT * _stable_sign("fo", rec.key))
            else:
                dot = (0.0, 0.0)
        dot = clamp_boards(dot[0], dot[1], margin=2.0)
        st.faceoff_dot = dot
        st.faceoff_release = st.t + 0.6
        st.flight = None
        st.pending_outcome = None
        st.pending_freeze = None
        st.pending_carrier = None
        st.last_goal = None        # play restarted; duplicate guard off
        # Pulled-goalie reconciliation at the faceoff after a goal
        # (Slice C8): he is back in the net for the draw even if
        # goalie_back was dropped, and the extra attacker leaves.
        for side in list(st.goal_return_pending):
            st.pulled[side] = False
            while len(st.on_ice[side]) > 5:
                extra = st.on_ice[side].pop()
                esk = st.skaters.get(extra)
                if esk is not None and extra not in st.penalty_box:
                    esk.state = "changing_off"
                    esk.state_until = st.t + 5.0
                    esk.tx, esk.ty = _bench_gate(side)
            if st.auth_strength.get(side) is not None:
                st.auth_strength[side] = min(
                    st.auth_strength[side], max(3, len(st.on_ice[side])))
            gpid = st.goalie[side]
            gsk = st.skaters.get(gpid) if gpid is not None else None
            if gsk is not None:
                gsk.state = "goalie"
                gsk.tx, gsk.ty = _net_x(side, attacking=False), 0.0
        st.goal_return_pending.clear()
        st.puck_x, st.puck_y = dot     # stoppage reset (allowed)
        st.puck_vx = st.puck_vy = 0.0
        st.puck_mode = "faceoff"
        for side in ("home", "away"):
            slots = self._faceoff_slots(st, side, dot)
            used = set()
            for pid in list(st.on_ice[side]):
                sk = st.skaters.get(pid)
                if sk is None:
                    continue
                role = sk.role if sk.role in slots else "F"
                if role in used:
                    role = "XF" if "XF" not in used else "F"
                used.add(role)
                sk.tx, sk.ty = clamp_boards(*slots[role], margin=2.0)
                sk.auth_x, sk.auth_y, sk.auth_t = sk.tx, sk.ty, st.t
                sk.state = "faceoff"
                sk.state_until = st.t + 2.5
            gpid = st.goalie[side]
            if gpid is not None and not st.pulled[side]:
                gsk = st.skaters.get(gpid)
                if gsk is not None:
                    gsk.tx, gsk.ty = _net_x(side, attacking=False), 0.0
        winner = _safe_pid(data.get("winner_player"))
        if winner is not None:
            self._set_carrier(st, winner, side=winner_side)
        else:
            st.carrier_id = None
            st.possession_side = winner_side
        self._cue(st, "faceoff", side=winner_side, pid=winner, pos=dot,
                  label="Faceoff", dur=2.5)

    def _ev_penalty(self, st, rec, idx):
        data = rec.data
        pid = _safe_pid(data.get("player"))
        side = self.side_of_team(data.get("team")) or self._event_side(data)
        minutes = _safe_minutes(data.get("minutes"))
        if minutes is None or minutes <= 0:
            minutes = 2.0
        sk = self._ensure_skater(st, pid, side=side)
        if sk is not None:
            side = sk.side
            # A second penalty while he sits is served after the first.
            # An event sent twice never gets here: feed() drops it.
            if pid in st.penalty_box and st.penalty_box[pid] > st.t:
                _start, old_minutes, _side = st.penalty_meta.get(
                    pid, (st.t, minutes, side))
                st.penalty_box[pid] += minutes * 60.0
                st.penalty_meta[pid] = (_start, old_minutes + minutes, side)
                sk.state_until = st.penalty_box[pid]
                self._cue(st, "penalty", side=side, pid=pid,
                          label="Penalty", dur=4.0)
                return
            is_goalie = sk.role == "G" or st.goalie.get(side) == pid
            if st.carrier_id == pid:
                st.carrier_id = None
                if st.flight is None and st.puck_mode == "carrier":
                    st.puck_mode = "loose"
                    st.loose_tx, st.loose_ty = st.puck_x, st.puck_y
            if is_goalie:
                # A goalie's minor is served by a skater: he stays in
                # the net, never simultaneously in the box (Slice C10).
                # The shorthanded unit arrives with the next snapshot;
                # cap actor sync at the reduced strength meanwhile.
                if st.auth_strength.get(side):
                    st.auth_strength[side] = max(
                        3, st.auth_strength[side] - 1)
                sk.state = "goalie"
            else:
                if pid in st.on_ice[side]:
                    st.on_ice[side].remove(pid)
                st.penalty_box[pid] = st.t + minutes * 60.0
                st.penalty_meta[pid] = (st.t, minutes, side)
                sk.state = "penalty_box"
                sk.state_until = st.t + minutes * 60.0
                sk.tx, sk.ty = _penalty_box_gate(side)
                if st.auth_strength.get(side) is not None:
                    st.auth_strength[side] = max(
                        3, min(st.auth_strength[side],
                               len(st.on_ice[side]) or 3))
        self._cue(st, "penalty", side=side, pid=pid, label="Penalty",
                  dur=4.0)

    def _ev_delayed_penalty(self, st, rec, idx):
        self._cue(st, "delayed_penalty", side=self._event_side(rec.data),
                  pid=_safe_pid(rec.data.get("player")),
                  label="Delayed penalty", dur=4.0)

    def _enter_solo(self, st, shooter=None, shooter_side=None, dur=8.0):
        """Shootout / penalty-shot presentation: shooter + goalies
        only, no 5v5 clutter (Slice C11).  Everyone else goes to the
        bench (invisible) until the next authoritative unit after
        the solo window restores them."""
        st.solo_until = max(st.solo_until, st.t + dur)
        for side in ("home", "away"):
            for pid in list(st.on_ice[side]):
                if pid == shooter:
                    continue
                sk = st.skaters.get(pid)
                if sk is not None and pid not in st.penalty_box:
                    sk.state = "bench"
                    sk.tx, sk.ty = _bench_gate(side)
            st.on_ice[side] = [shooter] if (
                shooter is not None and side == shooter_side) else []

    def _ev_penalty_shot(self, st, rec, idx):
        data = rec.data
        shooter = _safe_pid(data.get("player"))
        side = self.side_of_team(data.get("team")) or self._event_side(data)
        info = self.roster.get(shooter)
        shooter_side = side or (info.side if info else None)
        self._enter_solo(st, shooter, shooter_side, dur=8.0)
        sk = self._ensure_on_ice(st, shooter, side=side)
        if sk is not None:
            if shooter not in st.on_ice[sk.side]:
                st.on_ice[sk.side] = [shooter]
            d = _attack_dir(sk.side)
            sk.x, sk.y = -20.0 * d, 0.0
            sk.vx = sk.vy = 0.0
            sk.tx, sk.ty = _net_x(sk.side) - 18.0 * d, 0.0
            sk.state = "penalty_shot"
            sk.state_until = st.t + 4.0
            st.flight = None
            st.pending_outcome = None
            # Stoppage reset (allowed): puck spotted on his stick.
            st.puck_off_x = math.cos(sk.heading) * self.CARRIER_OFFSET_FT
            st.puck_off_y = math.sin(sk.heading) * self.CARRIER_OFFSET_FT
            st.puck_x, st.puck_y = sk.x + st.puck_off_x, \
                sk.y + st.puck_off_y
            st.puck_vx = st.puck_vy = 0.0
            st.puck_mode = "carrier"
            self._set_carrier(st, shooter, side=sk.side)
        self._cue(st, "penalty_shot", side=side, pid=shooter,
                  label="Penalty shot", dur=4.0)

    def _ev_goalie_freeze(self, st, rec, idx):
        data = rec.data
        goalie = _safe_pid(data.get("goalie"))
        side = self.side_of_team(data.get("team")) or self._event_side(data)
        gsk = self._ensure_on_ice(st, goalie, side=side, role="G")
        st.carrier_id = None
        st.possession_side = side
        if gsk is not None:
            gsk.state = "goalie_freeze"
            gsk.state_until = st.t + 2.0
        self._cue(st, "goalie_freeze", side=side, pid=goalie,
                  label="Covered", dur=3.0)
        if gsk is None or math.hypot(st.puck_x - gsk.x,
                                     st.puck_y - gsk.y) <= 3.0:
            st.flight = None
            st.puck_mode = "dead"      # covered where it lies
            st.puck_vx *= 0.25
            st.puck_vy *= 0.25
        else:
            # No snap into the glove: the puck slides/flies to him and
            # is covered on arrival (a faceoff reset may supersede).
            st.pending_freeze = (goalie, side, rec.key)
            if st.flight is not None:
                fl = self._retarget_flight(
                    st, gsk.x, gsk.y, kind="settle",
                    speed=self.LOOSE_SPEED, target_pid=goalie)
                fl.arrival_carrier = None
                fl.rebound_side = None
                st.pending_outcome = None
            else:
                self._launch_flight(st, "settle", gsk.x, gsk.y,
                                    self.LOOSE_SPEED, min_dur=0.22,
                                    target_pid=goalie)

    def _goalie_pull(self, st, rec, pulled):
        side = self.side_of_team(rec.data.get("team")) or \
            self._event_side(rec.data)
        if side is None:
            return
        st.pulled[side] = pulled
        if pulled:
            st.goal_return_pending.discard(side)
            if st.auth_strength.get(side) is not None:
                st.auth_strength[side] = min(
                    6, st.auth_strength[side] + 1)
        elif st.auth_strength.get(side) is not None:
            st.auth_strength[side] = max(
                3, min(5, st.auth_strength[side]))
        gpid = st.goalie[side]
        gsk = st.skaters.get(gpid) if gpid is not None else None
        if gsk is not None:
            if pulled:
                gsk.state = "changing_off"
                gsk.state_until = st.t + 6.0
                gsk.tx, gsk.ty = _bench_gate(side)
            else:
                gsk.state = "goalie"
                gsk.tx, gsk.ty = _net_x(side, attacking=False), 0.0
        self._cue(st, "goalie_pulled" if pulled else "goalie_back",
                  side=side, pid=gpid,
                  label="Goalie pulled" if pulled else "Goalie back",
                  dur=4.0)

    def _ev_goalie_pulled(self, st, rec, idx):
        self._goalie_pull(st, rec, True)

    def _ev_delayed_extra_attacker(self, st, rec, idx):
        self._goalie_pull(st, rec, True)

    def _ev_goalie_back(self, st, rec, idx):
        self._goalie_pull(st, rec, False)

    def _ev_icing(self, st, rec, idx):
        side = self._event_side(rec.data)
        st.carrier_id = None
        if side:
            d = _attack_dir(side)
            self._launch_flight(st, "scatter", _net_x(side) + 8.0 * d,
                                18.0 * _stable_sign("icing", rec.key),
                                self.PASS_SPEED, min_dur=0.32)
        self._cue(st, "icing", side=side,
                  pid=_safe_pid(rec.data.get("player")),
                  label="Icing", dur=3.0)

    def _ev_offside(self, st, rec, idx):
        st.carrier_id = None
        st.flight = None
        st.pending_outcome = None
        st.puck_mode = "dead"      # whistle: drifts to a stop in place
        self._cue(st, "offside", side=self._event_side(rec.data),
                  pid=_safe_pid(rec.data.get("player")),
                  label="Offside", dur=3.0)

    def _ev_fight(self, st, rec, idx):
        pid = _safe_pid(rec.data.get("player"))
        sk = self._ensure_on_ice(st, pid)
        if sk is not None:
            sk.state = "fighting"
            sk.state_until = st.t + 4.0
        opponent = _safe_pid(rec.data.get("opponent"))
        if opponent is not None:
            osk = self._ensure_on_ice(st, opponent)
            if osk is not None:
                osk.state = "fighting"
                osk.state_until = st.t + 4.0
        st.carrier_id = None
        st.flight = None
        st.pending_outcome = None
        st.puck_mode = "dead"      # whistle: drifts to a stop in place
        self._cue(st, "fight", side=self._event_side(rec.data), pid=pid,
                  label="Fight", dur=5.0)

    def _ev_brawl(self, st, rec, idx):
        st.carrier_id = None
        st.flight = None
        st.pending_outcome = None
        st.puck_mode = "dead"
        self._cue(st, "brawl", label="Line brawl", dur=5.0)

    def _ev_line_change(self, st, rec, idx):
        """Explicit line change if emitted.  Accepted payloads:
        {team, players_on/incoming/on: [pid|Player], players_off/
         outgoing/off: [...]} or {on_ice_home, on_ice_away}."""
        data = rec.data
        if data.get("on_ice_home") is not None or \
                data.get("on_ice_away") is not None:
            fake = _Recorded(seq=rec.seq, t=rec.t, type="skate",
                             key=rec.key, data={
                                 "on_ice_home": data.get("on_ice_home"),
                                 "on_ice_away": data.get("on_ice_away"),
                                 "positions": data.get("positions") or {},
                                 "possession_player": st.carrier_id})
            self._ev_skate(st, fake, idx)
            return
        side = self.side_of_team(data.get("team")) or self._event_side(data)
        if side is None:
            return
        off = data.get("players_off") or data.get("outgoing") or \
            data.get("off") or []
        on = data.get("players_on") or data.get("incoming") or \
            data.get("on") or []
        if not isinstance(off, (list, tuple)):
            off = []
        if not isinstance(on, (list, tuple)):
            on = []
        for raw in off:
            pid = _safe_pid(getattr(raw, "id", raw))
            if pid is None:
                continue
            if pid in st.on_ice[side]:
                st.on_ice[side].remove(pid)
            sk = st.skaters.get(pid)
            if sk is not None and pid not in st.penalty_box:
                sk.state = "changing_off"
                sk.state_until = st.t + 5.0
                sk.tx, sk.ty = _bench_gate(side)
        other = "away" if side == "home" else "home"
        for slot, raw in enumerate(on):
            pid = _safe_pid(getattr(raw, "id", raw))
            if pid is None or pid in st.on_ice[side]:
                continue
            if len(st.on_ice[side]) >= 6:
                break                   # too-many-men cap
            existed = pid in st.skaters
            sk = self._ensure_skater(st, pid, side=side)
            if sk is None:
                continue
            if pid in st.on_ice[other]:
                st.on_ice[other].remove(pid)
            # No teleport for a framed skater (Slice D9): only a new
            # record or a man fully on the bench appears at the gate.
            if not existed or sk.state == "bench":
                sk.x, sk.y = _bench_gate(side, slot)
                sk.vx = sk.vy = 0.0
            self._release_box(st, pid, to_bench=False)
            sk.state = "changing_on"
            sk.state_until = st.t + 6.0
            st.on_ice[side].append(pid)
        if st.on_ice[side]:
            st.auth_strength[side] = len(st.on_ice[side])
        self._cue(st, "line_change", side=side, label="Line change", dur=2.0)

    def _ev_shootout_start(self, st, rec, idx):
        self._enter_solo(st, None, None, dur=180.0)
        st.carrier_id = None
        st.possession_side = None
        st.flight = None
        st.pending_outcome = None
        st.puck_mode = "dead"
        st.puck_x, st.puck_y = 0.0, 0.0     # stoppage reset (allowed)
        st.puck_vx = st.puck_vy = 0.0
        self._cue(st, "shootout", label="Shootout", dur=4.0)

    def _ev_shootout_attempt(self, st, rec, idx):
        data = rec.data
        shooter = _safe_pid(data.get("shooter"))
        goalie = _safe_pid(data.get("goalie"))
        side = self.side_of_team(data.get("shooting_team")) or \
            self._event_side(data)
        info = self.roster.get(shooter)
        shooter_side = side or (info.side if info else None)
        self._enter_solo(st, shooter, shooter_side, dur=8.0)
        sk = self._ensure_on_ice(st, shooter, side=side)
        gsk = self._ensure_on_ice(st, goalie, role="G")
        st.carrier_id = None        # cleared between attempts
        if sk is not None:
            if shooter not in st.on_ice[sk.side]:
                st.on_ice[sk.side] = [shooter]
            d = _attack_dir(sk.side)
            sk.x, sk.y = 0.0, 0.0
            sk.vx = sk.vy = 0.0
            sk.tx, sk.ty = _net_x(sk.side) - 16.0 * d, 0.0
            sk.state = "shootout"
            sk.state_until = st.t + 4.0
            # Stoppage reset (allowed): puck spotted at center ice.
            st.puck_x, st.puck_y = sk.x, sk.y
            st.puck_vx = st.puck_vy = 0.0
            st.possession_side = sk.side
            tx = _net_x(sk.side) + (0.8 * d if data.get("scored")
                                    else -2.0 * d)
            self._launch_flight(
                st, "shot", tx, 1.0 * _stable_sign("so", rec.key),
                self.SHOT_SPEED / 3.0, min_dur=0.8,
                goal_mouth_side=sk.side if data.get("scored") else None)
        if gsk is not None:
            gsk.state = "goalie_save"
            gsk.state_until = st.t + 2.0
        self._cue(st, "shootout_attempt", side=side, pid=shooter,
                  label="Shootout attempt", dur=4.0)

    def _ev_shootout_end(self, st, rec, idx):
        st.solo_until = -1e9
        st.carrier_id = None
        self._cue(st, "shootout_end",
                  side=self.side_of_team(rec.data.get("winner")),
                  label="Shootout over", dur=5.0)

    # -- formation system selection -----------------------------------------
    def _system_for(self, st, side):
        """Pick the formation system for one unit from phase, manpower,
        possession, puck zone/depth, score and clock.

        Explicit phase codes from the sim win where they name a shape;
        generic phases (forecheck / pp_setup / pk_coverage / nz_play)
        are refined by situation: PP umbrella vs 1-3-1 by puck depth,
        PK box vs diamond by manpower and puck height, forecheck
        2-1-2 / 1-2-2 / 1-4 and neutral 1-2-2 / 1-1-3 by score/clock,
        backcheck lanes when a rush is entering our half, extra
        attacker at 6v5 with the goalie pulled."""
        phase = (st.phases.get(side) or "").lower()
        other = "away" if side == "home" else "home"
        n_us = len(st.on_ice[side])
        n_them = len(st.on_ice[other])
        has_puck = st.possession_side == side
        opp_has = st.possession_side == other
        d = _attack_dir(side)
        puck_u = st.puck_x * d
        puck_oz = puck_u > BLUE_LINE_X_FT
        puck_dz = puck_u < -BLUE_LINE_X_FT
        score_diff = (st.home_score - st.away_score) * (1 if side == "home"
                                                        else -1)
        late = st.period >= 3 and st.clock <= 360.0
        explicit = {
            "pp_131": "pp_131", "pp_1_3_1": "pp_131",
            "pp_umbrella": "pp_umbrella", "pk_diamond": "pk_diamond",
            "pk_box": "pk_box", "forecheck_212": "forecheck_212",
            "forecheck_122": "forecheck_122",
            "forecheck_14": "forecheck_14",
            "neutral_122": "neutral_122", "neutral_113": "neutral_113",
            "backcheck": "backcheck", "extra_attacker": "extra_attacker",
            "rush": "rush",
        }
        if phase in explicit:
            return explicit[phase]

        def forecheck_choice():
            if n_us < n_them:
                return "forecheck_122"      # PK press: one man, trap lanes
            if late and score_diff > 0:
                return "forecheck_14"       # protect a late lead
            if late and score_diff < 0:
                return "forecheck_212"      # chase a late deficit
            if puck_u >= 68.0:
                return "forecheck_212"      # puck buried: send two
            return "forecheck_122"          # puck high: lock the lanes

        def pp_choice():
            if n_us >= 6 and n_us - n_them < 2:
                return "extra_attacker"
            # 6v4 (delayed-penalty extra attacker whose goalie_back
            # is late in the stream, or a genuine PP pull): the
            # power-play shape reads correctly, extra-attacker does
            # not (Slice D3).
            if n_us >= 5 and (puck_u >= 58.0 or abs(st.puck_y) >= 18.0):
                return "pp_131"             # set up low / on a flank
            return "pp_umbrella"            # puck high, 4v3, or resetting

        def pk_choice():
            if n_us <= 3:
                return "pk_diamond"         # 5v3: tight triangle/diamond
            if puck_u > -52.0:
                return "pk_diamond"         # puck high: pressure the QB
            return "pk_box"                 # puck low: collapse the box

        # 6v5: pulled goalie and the extra man is on.  At 6v4 the
        # PP shape wins (see pp_choice).
        if st.pulled[side] and n_us >= 6 and n_us - n_them < 2:
            if has_puck or puck_u > -BLUE_LINE_X_FT:
                return "extra_attacker" if puck_oz else "rush"
            return "dz_coverage"
        if phase in ("pp_setup",) or (n_us > n_them and has_puck):
            if puck_dz:
                return "pp_breakout"
            return pp_choice() if puck_oz else "rush"
        if phase in ("pk_coverage",) or (n_us < n_them and opp_has
                                         and puck_dz):
            return pk_choice()
        if phase in ("forecheck", "pk_forecheck"):
            return forecheck_choice()
        if phase in ("breakout", "pp_breakout"):
            return phase
        if phase == "oz_attack":
            if n_us >= 6 and n_us - n_them >= 2:
                return pp_choice()
            return "extra_attacker" if n_us >= 6 else "oz_spread"
        if phase == "dz_coverage":
            return pk_choice() if n_us < n_them else "dz_coverage"
        # No (or neutral) phase: derive from possession and puck zone.
        if has_puck:
            if puck_dz:
                return "breakout"
            if puck_oz:
                if n_us > n_them:
                    return pp_choice()
                return "extra_attacker" if n_us >= 6 else "oz_spread"
            return "rush"
        if opp_has:
            if puck_oz:
                return forecheck_choice()
            if puck_dz:
                return pk_choice() if n_us < n_them else "dz_coverage"
            # Neutral zone against the rush: backcheck lanes once it
            # reaches our half, otherwise set the trap (1-1-3 passive
            # with a late lead or on the kill, 1-2-2 otherwise).
            if puck_u < -8.0:
                return "backcheck"
            if n_us < n_them or (late and score_diff > 0):
                return "neutral_113"
            return "neutral_122"
        # Loose puck: press one man deep, protect the house at home.
        if puck_oz:
            return "forecheck_122"
        if puck_dz:
            return pk_choice() if n_us < n_them else "dz_coverage"
        return "neutral_122"

    def _refresh_formation(self, st):
        # Quick key first: _system_for is a pure function of these
        # buckets (puck-zone thresholds, manpower, phase, possession,
        # pulled, late/score), so when the quick key is unchanged the
        # systems -- and therefore the formation -- cannot have
        # changed either.  This skips two _system_for calls on most
        # integration steps (cold-scrub cost, Slice D2).
        px, py = st.puck_x, st.puck_y
        clock_now = st.clock - max(0.0, st.t - st.clock_t)
        quick = (tuple(st.on_ice["home"]), tuple(st.on_ice["away"]),
                 st.possession_side, st.carrier_id,
                 st.phases["home"], st.phases["away"],
                 st.pulled["home"], st.pulled["away"],
                 st.home_score - st.away_score,
                 st.period >= 3 and clock_now <= 360.0,
                 int(px // 5), int(py // 5), abs(py) >= 18.0,
                 px > -68.0, px > -58.0, px > -52.0, px > -25.0,
                 px > -8.0, px > 8.0, px > 25.0, px > 52.0,
                 px > 58.0, px > 68.0)
        if quick == st.formation_quick_key:
            return
        st.formation_quick_key = quick
        systems = (self._system_for(st, "home"),
                   self._system_for(st, "away"))
        key = quick + systems
        if key == st.formation_key:
            return
        st.formation_key = key
        st.formation_t = st.t
        # Slots are computed from the puck's 5 ft cell centre and
        # memoized: refresh already only triggers on cell change, so
        # exact-puck slots bought nothing but recomputation.
        cell_puck = (int(px // 5) * 5 + 2.5, int(py // 5) * 5 + 2.5)
        for side, system in zip(("home", "away"), systems):
            ids = [pid for pid in st.on_ice[side] if pid in st.skaters]
            if not ids:
                continue
            players = [(pid, st.skaters[pid].role, st.skaters[pid].x,
                        st.skaters[pid].y,
                        getattr(self.roster.get(pid), "archetype", ""))
                       for pid in ids]
            count = max(3, len(ids))
            cache_key = (system, side, count, cell_puck)
            slots = self._slot_cache.get(cache_key)
            if slots is None:
                slots = formation_slots(system, side, puck=cell_puck,
                                        count=count)
                if len(self._slot_cache) < 8192:
                    self._slot_cache[cache_key] = slots
            current = {pid: st.skaters[pid].slot for pid in ids}
            akey=(system,side,tuple(ids),cell_puck,tuple(current[p] for p in ids),
                  tuple(getattr(self.roster.get(p),"archetype","") for p in ids),
                  tuple((int(st.skaters[p].x//5),int(st.skaters[p].y//5)) for p in ids))
            assigned=self._assign_cache.get(akey)
            if assigned is None:
                assigned=assign_formation(players,slots,side=side,current=current)
                if len(self._assign_cache)>=4096: self._assign_cache.clear()
                self._assign_cache[akey]=assigned
            for pid, (name, (sx, sy)) in assigned.items():
                sk = st.skaters[pid]
                sk.slot, sk.slot_x, sk.slot_y = name, sx, sy


    # -- integration ----------------------------------------------------------
    def _integrate(self, st, dt):
        if not (dt > 0) or not math.isfinite(dt):
            return
        dt = min(dt, 1.0)
        t_end = st.t + dt
        # Timed handoffs.
        if st.pending_carrier is not None and t_end >= st.pending_carrier[1]:
            pid, _at = st.pending_carrier
            st.pending_carrier = None
            # Battle winner: held only if the puck reached him, else it
            # keeps travelling to his stick (no pending-carrier snap).
            if st.flight is None:
                self._reconcile_carrier(st, pid)
            else:
                self._set_carrier(st, pid)
        for pid in [p for p, exp in st.penalty_box.items() if t_end >= exp]:
            # Released to the bench area; the authoritative unit list
            # decides when he is actually back on the ice.
            self._release_box(st, pid)
        self._refresh_formation(st)
        self._integrate_puck(st, dt, t_end)
        self._integrate_skaters(st, dt, t_end)
        if st.puck_mode == "carrier" and st.carrier_id is not None:
            csk = st.skaters.get(st.carrier_id)
            if csk is None:
                st.puck_mode = "loose"
                st.loose_tx, st.loose_ty = st.puck_x, st.puck_y
            elif math.hypot(st.puck_x - csk.x, st.puck_y - csk.y) > 3.0:
                # Safety net for any path that changed carrier without
                # reconciling: travel to the stick, never snap to it.
                self._launch_flight(st, "settle", csk.x, csk.y,
                                    self.SETTLE_SPEED, min_dur=0.2,
                                    arrival_carrier=st.carrier_id,
                                    target_pid=st.carrier_id)
            else:
                # Smoothed stick offset: the desired offset follows the
                # carrier's heading, but the actual offset vector swings
                # toward it at a capped rate, so a heading flip (stop /
                # reversal) stickhandles the puck around instead of
                # jumping it 3.4 ft across his body in one step.
                prev_x, prev_y = st.puck_x, st.puck_y
                want_x = math.cos(csk.heading) * self.CARRIER_OFFSET_FT
                want_y = math.sin(csk.heading) * self.CARRIER_OFFSET_FT
                dx, dy = want_x - st.puck_off_x, want_y - st.puck_off_y
                dist = math.hypot(dx, dy)
                step = self.CARRIER_OFFSET_RATE * dt
                if dist <= step:
                    st.puck_off_x, st.puck_off_y = want_x, want_y
                elif dist > 0:
                    st.puck_off_x += dx / dist * step
                    st.puck_off_y += dy / dist * step
                x, y = csk.x + st.puck_off_x, csk.y + st.puck_off_y
                vx = (x - prev_x) / dt
                vy = (y - prev_y) / dt
                if not (-99.75 <= x <= 99.75 and -42.25 <= y <= 42.25
                        and (-72.0 <= x <= 72.0 or -14.5 <= y <= 14.5)):
                    x, y, vx, vy, _h = _collide_boards(
                        x, y, vx, vy, PUCK_RADIUS_FT,
                        self.BOARD_RESTITUTION, self.BOARD_FRICTION)
                if max(abs(prev_x), abs(x)) >= 88.0 and \
                        min(abs(prev_y), abs(y)) <= 4.5:
                    x, y, _z, vx, vy, _vz, _h = _sweep_net_puck(
                        prev_x, prev_y, 0.0, x, y, 0.0, vx, vy, 0.0,
                        exit_ok=True, dt=dt)
                st.puck_x, st.puck_y = x, y
                st.puck_z = st.puck_vz = 0.0
                st.puck_off_x, st.puck_off_y = x - csk.x, y - csk.y
                st.puck_vx, st.puck_vy = vx, vy
        elif st.puck_mode == "faceoff" and t_end >= st.faceoff_release:
            if st.carrier_id is not None:
                # Winner collects it: held if close, else it slides to
                # his stick as a settle flight.
                self._reconcile_carrier(st, st.carrier_id)
            else:
                st.puck_mode = "loose"
                st.loose_tx, st.loose_ty = st.faceoff_dot

    def _puck_collide(self, st, x0, y0, z0, x, y, z, vx, vy, vz, h,
                      exit_ok=False, allow_out=False):
        """Swept boards + net barrier for one puck substep.

        The net test is continuous over the whole segment (posts,
        crossbar, side/back/top netting), so fast shots cannot tunnel.
        Inside the netting the puck is damped hard; an explicit
        over-glass puck skips the boards (the only way out)."""
        x, y, z, vx, vy, vz, hit = _sweep_net_puck(
            x0, y0, z0, x, y, z, vx, vy, vz, exit_ok=exit_ok, dt=h)
        if hit and st.flight is not None:
            st.flight.bounces += 1
        if not allow_out:
            x, y, vx, vy, bhit = _collide_boards(
                x, y, vx, vy, PUCK_RADIUS_FT,
                self.BOARD_RESTITUTION, self.BOARD_FRICTION)
            if bhit and st.flight is not None:
                st.flight.bounces += 1
        if _net_sign_at(x, y) is not None and z < _net_top_z(abs(x)):
            damp = math.exp(-4.0 * h)
            vx, vy, vz = vx * damp, vy * damp, vz * damp
        return x, y, z, vx, vy, vz

    def _land_flight(self, st, fl, t_end, timed_out=False):
        """Flight arrival/timeout at the puck's current position and
        velocity -- nothing is snapped to the target point."""
        st.flight = None
        st.puck_vx, st.puck_vy = fl.vx, fl.vy
        if st.pending_outcome is not None:
            outcome = st.pending_outcome
            st.pending_outcome = None
            saved_t = st.t
            st.t = t_end
            self._apply_outcome(st, outcome, None, from_flight=True,
                                retries=fl.retries)
            st.t = saved_t
            return
        if st.pending_freeze is not None:
            _goalie, _side, _seq = st.pending_freeze
            st.pending_freeze = None
            st.puck_mode = "dead"      # covered on arrival, in place
            st.puck_vx *= 0.25
            st.puck_vy *= 0.25
            return
        if fl.arrival_carrier is not None:
            if self._enter_carrier(st, fl.arrival_carrier):
                return
            sk = st.skaters.get(fl.arrival_carrier)
            if timed_out and sk is not None and fl.retries < 2 and \
                    math.hypot(sk.x - st.puck_x, sk.y - st.puck_y) > 6.0:
                # Receiver never got reachable (behind the net, say):
                # one more settle leg rather than a snap or a give-up.
                self._launch_flight(st, "settle", sk.x, sk.y,
                                    self.SETTLE_SPEED, min_dur=0.2,
                                    arrival_carrier=fl.arrival_carrier,
                                    target_pid=fl.arrival_carrier,
                                    retries=fl.retries + 1)
                return
            if sk is not None:
                # Close but not held: loose, sliding toward his stick;
                # the next skate snapshot reconciles possession.
                st.carrier_id = fl.arrival_carrier
                st.possession_side = sk.side
                st.puck_mode = "loose"
                st.loose_tx, st.loose_ty = sk.x, sk.y
                return
        elif fl.rebound_side is not None:
            self._launch_rebound(
                st, _Recorded(seq=st.last_seq, t=st.t, type="save"),
                fl.rebound_side)
            return
        st.puck_mode = "loose"
        st.loose_tx, st.loose_ty = st.puck_x, st.puck_y

    def _integrate_puck(self, st, dt, t_end):
        fl = st.flight
        if fl is not None:
            # Substepped physics: accel-capped steering toward the
            # (possibly moving) target, hard boards/nets.  Position is
            # only ever integrated, so displacement per step is bounded
            # by the kind's speed cap -- no crazy-distance jumps.
            n = max(1, int(math.ceil(dt / self.PUCK_SUBSTEP)))
            h = dt / n
            exit_ok = fl.kind in ("rebound", "deflect", "scatter",
                                  "settle", "pass")
            for i in range(n):
                tx, ty, tvx, tvy = fl.x1, fl.y1, 0.0, 0.0
                if fl.target_pid is not None:
                    tsk = st.skaters.get(fl.target_pid)
                    if tsk is not None:
                        tx, ty, tvx, tvy = tsk.x, tsk.y, tsk.vx, tsk.vy
                        fl.x1, fl.y1 = tx, ty
                dx, dy = tx - st.puck_x, ty - st.puck_y
                dist = math.hypot(dx, dy)
                if dist > 1e-9:
                    ux, uy = dx / dist, dy / dist
                else:
                    ux, uy = 1.0, 0.0
                if fl.brake > 0:
                    rel = min(fl.cap, math.sqrt(
                        2.0 * fl.brake * max(0.0, dist - 0.5)) + 2.0)
                    want_vx, want_vy = tvx + ux * rel, tvy + uy * rel
                else:
                    want_vx, want_vy = ux * fl.cap, uy * fl.cap
                want_sp = math.hypot(want_vx, want_vy)
                if want_sp > fl.cap and want_sp > 0:
                    want_vx *= fl.cap / want_sp
                    want_vy *= fl.cap / want_sp
                    want_sp = fl.cap
                speed = math.hypot(fl.vx, fl.vy)
                dvx, dvy = want_vx - fl.vx, want_vy - fl.vy
                dv = math.hypot(dvx, dvy)
                lim = max(fl.accel, fl.brake * 1.4) * h \
                    if want_sp < speed else fl.accel * h
                if dv > lim and dv > 0:
                    fl.vx += dvx / dv * lim
                    fl.vy += dvy / dv * lim
                else:
                    fl.vx, fl.vy = want_vx, want_vy
                # Height: critically-damped spring to the flight's
                # target height (shot under the bar, over-glass over
                # it); crossbar/top-netting CCD reads this z.
                az = 45.0 * (fl.z1 - st.puck_z) - 12.0 * st.puck_vz
                st.puck_vz += az * h
                x0, y0, z0 = st.puck_x, st.puck_y, st.puck_z
                x = x0 + fl.vx * h
                y = y0 + fl.vy * h
                z = max(0.0, z0 + st.puck_vz * h)
                x, y, z, fl.vx, fl.vy, st.puck_vz = self._puck_collide(
                    st, x0, y0, z0, x, y, z, fl.vx, fl.vy, st.puck_vz,
                    h, exit_ok=exit_ok, allow_out=fl.allow_out)
                st.puck_x, st.puck_y, st.puck_z = x, y, z
                st.puck_vx, st.puck_vy = fl.vx, fl.vy
                # Arrival: proximity, or having passed the target plane
                # at impact speed.  Land where the puck is.
                dx, dy = tx - x, ty - y
                dist = math.hypot(dx, dy)
                speed = math.hypot(fl.vx, fl.vy)
                arrive_r = max(0.8, speed * h * 1.6)
                passed = (dx * fl.vx + dy * fl.vy) < 0 and dist < 3.0
                out = fl.allow_out and (abs(x) >= HALF_LENGTH_FT + 1.0
                                        or abs(y) >= HALF_WIDTH_FT + 1.0)
                if dist <= arrive_r or passed or out:
                    self._land_flight(st, fl, st.t + (i + 1) * h)
                    return
            if t_end >= fl.deadline:
                self._land_flight(st, fl, t_end, timed_out=True)
            return
        if st.puck_mode in ("loose", "dead"):
            # Loose: accel-capped steering to the loose target with
            # friction; dead: friction only (whistle / covered / in the
            # netting / in the stands), drifting to a stop where it lies.
            # Both bank off the boards and collide with the nets; a
            # loose puck that rims around the corner keeps its tangential
            # speed instead of pinning to the boards.
            n = max(1, int(math.ceil(dt / self.PUCK_SUBSTEP)))
            h = dt / n
            for _i in range(n):
                vx, vy = st.puck_vx, st.puck_vy
                if st.puck_mode == "loose":
                    dx = st.loose_tx - st.puck_x
                    dy = st.loose_ty - st.puck_y
                    dist = math.hypot(dx, dy)
                    if dist > 0.35:
                        want = min(self.LOOSE_SPEED,
                                   math.sqrt(2.0 * 90.0 * dist) + 1.0)
                        want_vx, want_vy = dx / dist * want, \
                            dy / dist * want
                    else:
                        want_vx = want_vy = 0.0
                    dvx, dvy = want_vx - vx, want_vy - vy
                    dv = math.hypot(dvx, dvy)
                    lim = (320.0 if math.hypot(want_vx, want_vy) <
                           math.hypot(vx, vy)
                           else self.PUCK_ACCEL["loose"]) * h
                    if dv > lim and dv > 0:
                        vx += dvx / dv * lim
                        vy += dvy / dv * lim
                    else:
                        vx, vy = want_vx, want_vy
                else:
                    speed = math.hypot(vx, vy)
                    if speed > 0:
                        dec = min(speed, 26.0 * h)
                        vx -= vx / speed * dec
                        vy -= vy / speed * dec
                        if math.hypot(vx, vy) < 0.4:
                            vx = vy = 0.0
                # Only a dead puck already outside (explicit over
                # glass) skips the boards; a loose puck crossing them
                # this substep banks back in.
                already_out = st.puck_mode == "dead" and (
                    abs(st.puck_x) > HALF_LENGTH_FT or
                    abs(st.puck_y) > HALF_WIDTH_FT)
                st.puck_vz -= 32.0 * h
                x0, y0, z0 = st.puck_x, st.puck_y, st.puck_z
                x, y = x0 + vx * h, y0 + vy * h
                z = z0 + st.puck_vz * h
                if z < 0.0:
                    z = 0.0
                    st.puck_vz = -st.puck_vz * 0.35 \
                        if abs(st.puck_vz) > 2.0 else 0.0
                x, y, z, vx, vy, st.puck_vz = self._puck_collide(
                    st, x0, y0, z0, x, y, z, vx, vy, st.puck_vz, h,
                    exit_ok=True, allow_out=already_out)
                st.puck_x, st.puck_y, st.puck_z = x, y, z
                st.puck_vx, st.puck_vy = vx, vy
        elif st.puck_mode == "faceoff":
            st.puck_vx = st.puck_vy = 0.0
            st.puck_z = st.puck_vz = 0.0

    def _style_of(self, pid):
        info = self.roster.get(pid)
        style = getattr(info, "style", None) if info else None
        return style if isinstance(style, dict) else {}

    def _desired_target(self, st, sk, t_end, support_rank=9):
        """(tx, ty, max_speed) for one skater this step."""
        pid = sk.pid
        if sk.state in ("changing_off", "bench", "injured"):
            return sk.tx, sk.ty, self.BURST_SPEED
        if sk.state == "penalty_box":
            return sk.tx, sk.ty, self.MAX_SPEED
        if sk.state == "knocked_down" and t_end < sk.state_until:
            return sk.x, sk.y, 0.0
        if sk.role == "G" or st.goalie.get(sk.side) == pid:
            if st.pulled[sk.side]:
                return _bench_gate(sk.side)[0], _bench_gate(sk.side)[1], \
                    self.BURST_SPEED
            # Crease angle/depth: sit on the puck-to-net line, challenge
            # to the top of the crease against a far/central puck, back
            # in as it gets close, and seal the post on sharp angles or
            # when the puck goes behind the net.
            own = _net_x(sk.side, attacking=False)
            play = _attack_dir(sk.side)     # from own net toward play
            ahead = (st.puck_x - own) * play    # puck depth in front
            _gstyle = self._style_of(pid)
            if ahead <= 0.0:
                post = 3.55 if st.puck_y >= 0 else -3.55
                # Puck-handling goalie leaves the crease to play it
                # behind the net; butterfly seals the post and waits.
                if _gstyle.get("puckplay", 1.0) >= 1.3:
                    return (own + play * 0.5,
                            _clamp(st.puck_y * 0.75, -9.0, 9.0),
                            self.GOALIE_SPEED * 1.35)
                return own + play * 1.25, post, self.GOALIE_SPEED
            if ahead > 75.0:
                out = 2.8                   # puck far away: stay ready
            else:
                out = _clamp(1.2 + ahead * 0.055, 1.2, 5.6)
            # Challenge depth by style: athletic out, butterfly deep.
            out = _clamp(out * _gstyle.get("depth", 1.0), 0.8, 7.0)
            if sk.state == "goalie_save" and t_end < sk.state_until:
                out += 0.8                  # push out to the shot
            dist = math.hypot(ahead, st.puck_y)
            ty = st.puck_y * out / max(dist, 1.0)       # on the angle
            if ahead < 18.0:
                # Sharp angle: blend from the angle line to the post.
                w = _clamp((18.0 - ahead) / 18.0, 0.0, 1.0)
                ty = ty * (1.0 - w) + _clamp(st.puck_y * 0.35,
                                             -3.6, 3.6) * w
            ty = _clamp(ty, -4.4, 4.4)
            tx = own + play * out * ahead / max(dist, 1.0)
            return tx, ty, self.GOALIE_SPEED
        if st.t < st.celebration_until and \
                st.celebration_side == sk.side and \
                pid in st.on_ice[sk.side]:
            # Deterministic mob ring around the scorer / net-front.
            ang = _stable_unit("celly", pid) * 2.0 * math.pi
            cx = _net_x(sk.side) - 16.0 * _attack_dir(sk.side)
            return cx + math.cos(ang) * 6.0, math.sin(ang) * 6.0, \
                self.MAX_SPEED
        if sk.state in ("faceoff", "battle", "hitting", "receiving",
                        "shooting", "penalty_shot", "shootout", "fighting",
                        "blocking") and t_end < sk.state_until:
            speed = self.BURST_SPEED if sk.state in (
                "battle", "hitting", "receiving", "penalty_shot",
                "shootout") else self.MAX_SPEED
            return sk.tx, sk.ty, speed
        if pid == st.carrier_id:
            # Carrier follows his authoritative spot; between snapshots he
            # keeps attacking his lane rather than stopping dead, cutting
            # off the boards toward the slot lane as he goes.
            age = st.t - sk.auth_t
            if age < 2.0:
                return sk.auth_x, sk.auth_y, self.BURST_SPEED
            d = _attack_dir(sk.side)
            _cstyle = self._style_of(pid)
            # Drive style: PF takes it to the crease lane, sniper/
            # playmaker cut to the slot, grinder keeps the wall.
            if _cstyle.get("net_front", 1.0) >= 1.4:
                lane_y = sk.y * 0.35
            elif _cstyle.get("shoot_bias", 1.0) >= 1.3 or \
                    _cstyle.get("pass", 1.0) >= 1.3:
                lane_y = sk.y * 0.55
            else:
                lane_y = sk.y * 0.85
            if abs(sk.y) > 24.0:
                lane_y = math.copysign(24.0, sk.y)
            return clamp_boards(sk.x + 18.0 * d, lane_y, margin=2.0) \
                + (self.BURST_SPEED * _cstyle.get("speed", 1.0),)
        # Everyone else: authoritative spot when fresh, formation slot as
        # the snapshot ages (the unit keeps its shape between snapshots).
        age = st.t - sk.auth_t
        # Beta11 lane G: snapshots arrive ~0.6 game-s apart and 84% of
        # authoritative spots are unchanged between them, so waiting
        # 1.5s before blending formation shape meant shape never
        # applied live: tokens parked on clustered sim spots (median
        # skater speed 0.0). Blend from 0.25s, capped at 0.6 so the
        # authoritative spot still anchors him.
        if sk.auth_t < -1e8:
            w = 1.0
        elif age < 0.2:
            w = 0.0
        elif age > 1.4:
            # Beta12: cap 0.6 -> 0.8.  Anchoring 40% to a parked
            # authoritative spot kept median skater speed at
            # 2 ft/game-s (slow-motion glide); the moving formation
            # slot is the purposeful motion between snapshots.
            w = 0.8
        else:
            w = (age - 0.2) / 1.2 * 0.8
        # Pressure / backcheck jobs cannot wait for the snapshot to age:
        # F1, the PK high man and backcheckers take their lane now.
        if age > 0.4 and sk.slot.startswith(("f1", "bc_", "pk_high")):
            w = max(w, 0.7)
        slot_x, slot_y = sk.slot_x, sk.slot_y
        # Support triangle around a teammate carrier in transition
        # (breakout / neutral / rush entry; set OZ shapes already form
        # their own triangles): nearest forward supports on the strong
        # side underneath the carrier, second forward holds the weak
        # lane level for the stretch pass, D trail through the middle.
        carrier = st.skaters.get(st.carrier_id) \
            if st.possession_side == sk.side else None
        if carrier is not None and carrier.pid != pid:
            d = _attack_dir(sk.side)
            puck_u = st.puck_x * d
            if puck_u < 30.0:
                strong = 1.0 if carrier.y >= 0 else -1.0
                if sk.role in _DEFENSE_ROLES:
                    if sk.slot.startswith(("d_", "point")):
                        trail_u = _clamp(carrier.x * d - 27.0, -80.0, 30.0)
                        slot_x += (d * trail_u - slot_x) * 0.5
                        slot_y += (slot_y * 0.55 - slot_y) * 0.5
                elif not sk.slot.startswith(("net_front", "bumper")):
                    rank = support_rank
                    if rank == 0:
                        # Strong-side support: underneath, inside lane
                        # when the carrier is on the boards.
                        sup_u = carrier.x * d - 9.0
                        sup_y = _clamp(carrier.y - strong * 15.0,
                                       -30.0, 30.0) \
                            if abs(carrier.y) > 20.0 else \
                            _clamp(carrier.y + strong * 16.0, -30.0, 30.0)
                        slot_x += (d * sup_u - slot_x) * 0.65
                        slot_y += (sup_y - slot_y) * 0.65
                    elif rank == 1:
                        # Weak-side lane discipline: stay wide and level,
                        # never drift across the middle to the puck.
                        sup_u = carrier.x * d - 2.0
                        sup_y = -strong * 21.0
                        slot_x += (d * sup_u - slot_x) * 0.65
                        slot_y += (sup_y - slot_y) * 0.65
        # Archetype movement inside the formation slot: same system,
        # different ice by style (mirrors simulation._archetype_spot).
        _style = self._style_of(pid)
        if _style and w > 0.0:
            _d = _attack_dir(sk.side)
            _u = slot_x * _d
            _pu = st.puck_x * _d
            _slot = sk.slot
            def _pull(tu, ty_, k):
                nonlocal slot_x, slot_y
                slot_x += (_d * tu - slot_x) * k
                slot_y += (ty_ - slot_y) * k
            if _style.get("net_front", 1.0) >= 1.25 and _slot.startswith(
                    ("wing", "flank", "slot", "extra", "backdoor")):
                _pull(80.0, 4.0 if slot_y >= 0 else -4.0, 0.75)
            elif _style.get("shoot_bias", 1.0) >= 1.4 and _slot.startswith(
                    ("wing", "flank")):
                _pull(66.0, 18.0 if slot_y >= 0 else -18.0, 0.60)
            elif _style.get("pass", 1.0) >= 1.3 and _slot.startswith(
                    ("wing", "flank")):
                _pull(58.0, 27.0 if slot_y >= 0 else -27.0, 0.50)
            elif _style.get("gap", 1.0) <= 0.85 and sk.role not in \
                    _DEFENSE_ROLES and _slot.startswith(
                        ("wing", "slot", "flank")):
                _pull(48.0, slot_y * 0.6, 0.55)   # two-way safety high
            if _slot.startswith(("point", "qb")):
                # OFD walks in / pinches down the wall when puck is low;
                # shutdown D holds the line and backs off.
                _pinch = _style.get("pinch", 1.0)
                _pull(_u + (_pinch - 1.0) * 16.0, slot_y, 0.8)
                if _pinch >= 1.4 and _pu > 55.0 and abs(st.puck_y) > 12.0:
                    _pull(52.0, math.copysign(29.0, st.puck_y), 0.45)
            if _slot.startswith(("d_left", "d_right")) and _pu < 30.0:
                # Gap control vs the rush: tight-gap D steps up toward
                # the carrier and closes his lane, loose-gap D
                # contains deeper in his own lane.
                _gap = _style.get("gap", 1.0)
                _pull(_u + (1.0 - _gap) * 22.0,
                      slot_y + (st.puck_y - slot_y)
                      * max(0.0, min(0.45, (1.0 - _gap) * 1.6)), 0.8)
            if _slot.startswith("f1"):
                _k = max(0.0, min(0.45,
                                  (_style.get("forecheck", 1.0) - 1.0)
                                  * 0.6))
                if _k:
                    slot_x += (st.puck_x - slot_x) * _k
                    slot_y += (st.puck_y - slot_y) * _k
            if _slot.startswith("wing_weak") and \
                    _style.get("shoot_bias", 1.0) >= 1.4:
                _pull(_u + 10.0, slot_y, 0.6)     # sniper stretches
            if _slot.startswith("d_retriever") and \
                    _style.get("breakout", 1.0) >= 1.3:
                _pull(_u - 4.0, st.puck_y * 0.8, 0.6)
        tx = sk.auth_x + (slot_x - sk.auth_x) * w
        ty = sk.auth_y + (slot_y - sk.auth_y) * w
        # Beta11 lane G idle motion: a skater who has arrived keeps
        # adjusting -- small deterministic orbit around his spot
        # (phase/radius per pid) instead of freezing dead until the
        # next snapshot. Amplitude grows with formation weight so a
        # fresh authoritative spot is honoured first.
        if sk.idle is None:
            sk.idle = (_stable_unit("idle", pid) * 6.283185307,
                       1.9 + 1.1 * _stable_unit("idle-w", pid))
        _ph, _om = sk.idle
        _amp = 0.7 + 1.0 * w
        tx += math.cos(_ph + st.t * _om) * _amp
        ty += math.sin(_ph * 1.7 + st.t * _om * 0.83) * _amp * 0.72
        # Weak-side / board-lane discipline on the formation share of
        # the target: a weak-side slot man does not get dragged across
        # the middle, a board-lane slot man stays on his wall.
        if w > 0.0 and abs(slot_y) >= 14.0:
            if slot_y > 0:
                ty = max(ty, 2.0 * w)
            else:
                ty = min(ty, -2.0 * w)
        speed = self.BURST_SPEED if sk.slot.startswith(
            ("f1", "bc_", "pk_high", "d_strong")) else self.MAX_SPEED
        if sk.state == "changing_on":
            speed = self.BURST_SPEED
        _sp_style = self._style_of(pid)
        speed *= _sp_style.get("speed", 1.0)
        if sk.slot.startswith("f1"):
            speed *= _sp_style.get("forecheck", 1.0) ** 0.5
        return tx, ty, speed


    def _integrate_skaters(self, st, dt, t_end):
        # Separation steering (teammates 7 ft, opponents 3.5 ft), computed
        # from start-of-step positions in pid order: deterministic.
        if st.skater_order is None:
            st.skater_order = sorted(st.skaters, key=str)
        active = [st.skaters[pid] for pid in st.skater_order
                  if pid in st.skaters and
                  (st.skaters[pid].state != "bench" or
                   pid in st.on_ice[st.skaters[pid].side])]
        sep = {sk.pid: [0.0, 0.0] for sk in active}
        for i, a in enumerate(active):
            if a.role == "G":
                continue
            for b in active[i + 1:]:
                if b.role == "G":
                    continue
                # Beta15 lane B corner separation: widen the wanted
                # gap near the boards/corner and push harder there.
                # (A tangential-to-boards rotation was A/B'd on the
                # qa_beta15_laneB corner stream and made clustering
                # WORSE -- men spread along the wall into each other;
                # radial + wider want + carrier yield won.  See
                # qa_beta15_laneB/REPORT.md.)
                mx, my = (a.x + b.x) * 0.5, (a.y + b.y) * 0.5
                corner = abs(mx) > 68.0 and abs(my) > 22.0
                boards = corner or abs(mx) > 88.0 or abs(my) > 34.0
                if abs(mx) > 80.0 and abs(my) < 9.0:
                    boards = False  # net-front: no boost into the frame
                want = 8.5 if a.side == b.side else 4.6
                if boards:
                    want += 1.6 if corner else 0.9
                dx, dy = b.x - a.x, b.y - a.y
                if dx>want or dx<-want or dy>want or dy<-want: continue
                dist = math.hypot(dx, dy)
                if dist >= want or dist < 1e-6:
                    continue
                push = (want - dist) / want * 10.0
                if dist < 3.9:  # token diameter ~5ft: keep numbers apart
                    push += (3.9 - dist) * 26.0
                if corner:
                    push *= 1.5
                ux, uy = dx / dist, dy / dist
                # Carrier yields a little in a corner pile instead of
                # being an immovable post everyone stacks against.
                wa = 0.35 if (a.pid == st.carrier_id and corner) else \
                    (0.0 if a.pid == st.carrier_id else 1.0)
                wb = 0.35 if (b.pid == st.carrier_id and corner) else \
                    (0.0 if b.pid == st.carrier_id else 1.0)
                sep[a.pid][0] -= ux * push * wa
                sep[a.pid][1] -= uy * push * wa
                sep[b.pid][0] += ux * push * wb
                sep[b.pid][1] += uy * push * wb
        # Support-triangle ranks around the carrier, once per step
        # (was a sort per skater per step).
        support_ranks = {}
        carrier = st.skaters.get(st.carrier_id) \
            if st.carrier_id is not None else None
        if carrier is not None:
            mates = [st.skaters[p] for p in st.on_ice[carrier.side]
                     if p in st.skaters and p != carrier.pid
                     and st.skaters[p].role
                     not in _DEFENSE_ROLES + ("G",)]
            mates.sort(key=lambda m: (
                (m.x-carrier.x)**2+(m.y-carrier.y)**2, str(m.pid)))
            support_ranks = {m.pid: i for i, m in enumerate(mates)}
        for sk in active:
            tx, ty, max_speed = self._desired_target(
                st, sk, t_end,
                support_rank=support_ranks.get(sk.pid, 9))
            # Smooth steering target: slot targets jump in 5ft puck
            # cells / on system change; raw targets = direction snaps.
            if math.hypot(tx - sk.stx, ty - sk.sty) > 28.0:
                sk.stx, sk.sty = tx, ty  # faceoff/line-change reset
            else:
                tau = 0.06 if (sk.pid == st.carrier_id or sk.role == "G") \
                    else self.TARGET_TAU
                k = dt / (dt + tau)
                sk.stx += (tx - sk.stx) * k
                sk.sty += (ty - sk.sty) * k
            tx, ty = sk.stx, sk.sty
            sk.tx, sk.ty = tx, ty
            dx, dy = tx - sk.x, ty - sk.y
            dist = math.hypot(dx, dy)
            if max_speed <= 0.0 or dist < 0.25:
                desired_vx, desired_vy = sk.ix, sk.iy
            else:
                # Arrive: ease into the spot instead of orbiting it.
                # Beta12: gain 1.4/floor 2.0 was the slow-motion creep
                # -- a man 5 ft from his spot wanted 7 ft/game-s, 2 ft
                # out he wanted 2.8, so most skater-frames sat under
                # 2 ft/game-s.  Gain 3.0/floor 5 keeps him skating
                # with purpose until he is basically there, then the
                # accel/decel caps (not an asymptote) stop him.
                want = min(max_speed, max(5.0, dist * 3.0))
                desired_vx = dx / dist * want + sep[sk.pid][0] + sk.ix
                desired_vy = dy / dist * want + sep[sk.pid][1] + sk.iy
                dsp = math.hypot(desired_vx, desired_vy)
                cap = max_speed * 1.15
                if dsp > cap:
                    desired_vx *= cap / dsp
                    desired_vy *= cap / dsp
            # Turning + acceleration: cap the perpendicular (centripetal)
            # component of the velocity change so heading change per step
            # is bounded (tighter at speed -- edges), and cap the total
            # velocity change by accel/decel.  A sharp reversal therefore
            # brakes into the turn instead of accelerating along the old
            # heading.
            speed = math.hypot(sk.vx, sk.vy)
            desired_speed = math.hypot(desired_vx, desired_vy)
            cap_speed = self.BURST_SPEED * 1.15
            if desired_speed > cap_speed:
                desired_vx *= cap_speed / desired_speed
                desired_vy *= cap_speed / desired_speed
                desired_speed = cap_speed
            # Beta12 obstacle braking: at calibrated burst speed a
            # carrier whose authoritative spot sits on/behind the goal
            # line drove straight into the net frame and his velocity
            # was killed in one step (dv 34 ft/game-s, heading snap --
            # qa_visualizer_engine accel/turning caps).  Cap the
            # desired velocity component toward boards/net by braking
            # distance so he pulls up / slides along instead.
            def _brake_cap(clearance):
                # Effective decel is half DECEL: jerk ramp + smoothed
                # steering target delay real braking by several steps,
                # and the naive cap overshot into the frame at burst
                # speed (dv 24 in qa_visualizer_engine).
                return math.sqrt(2.0 * self.DECEL * 0.5 *
                                 max(0.0, clearance)) + 1.0
            if desired_vx * sk.x > 0:      # heading for the end boards
                cap_x = _brake_cap(97.0 - abs(sk.x))
                if abs(desired_vx) > cap_x:
                    desired_vx = math.copysign(cap_x, desired_vx)
                if abs(sk.y) < 7.5 and abs(sk.x) > 68.0:
                    # Net front / frame face: clearance goes negative
                    # once beside the frame, capping approach at the
                    # 2 ft/game-s floor so contact never kills a
                    # 5-8 ft/game-s velocity in one step.
                    cap_n = _brake_cap(84.0 - abs(sk.x))
                    if abs(desired_vx) > cap_n:
                        desired_vx = math.copysign(cap_n, desired_vx)
            if desired_vy * sk.y > 0:      # heading for the side boards
                cap_y = _brake_cap(39.5 - abs(sk.y))
                if abs(desired_vy) > cap_y:
                    desired_vy = math.copysign(cap_y, desired_vy)
            if abs(sk.x) > 84.0 and desired_vy * sk.y < 0 and \
                    abs(sk.y) > 3.0:
                # Beside/behind the net, cutting across its frame.
                cap_y = _brake_cap(abs(sk.y) - 4.5)
                if abs(desired_vy) > cap_y:
                    desired_vy = math.copysign(cap_y, desired_vy)
            desired_speed = math.hypot(desired_vx, desired_vy)
            dvx, dvy = desired_vx - sk.vx, desired_vy - sk.vy
            if speed > 0.5:
                ux, uy = sk.vx / speed, sk.vy / speed
                par = dvx * ux + dvy * uy
                perp_x, perp_y = dvx - par * ux, dvy - par * uy
                perp = math.hypot(perp_x, perp_y)
                turn_rate = 4.4 / (1.0 + speed / 12.0)   # rad per game-s
                max_perp = speed * turn_rate * dt
                if perp > max_perp and perp > 0:
                    perp_x *= max_perp / perp
                    perp_y *= max_perp / perp
                    dvx, dvy = par * ux + perp_x, par * uy + perp_y
            dv = math.hypot(dvx, dvy)
            limit = (self.ACCEL if desired_speed >= speed else
                     self.DECEL) * dt
            if dv > limit and dv > 0:
                dvx, dvy = dvx / dv * limit, dvy / dv * limit
            # Jerk limit: accel vector ramps, never flips in one step
            # (EHM-like glide; kills stop/start + turn snap).
            want_ax, want_ay = dvx / dt, dvy / dt
            dax, day = want_ax - sk.ax, want_ay - sk.ay
            da = math.hypot(dax, day)
            max_da = self.JERK * dt
            if da > max_da and da > 0:
                dax, day = dax / da * max_da, day / da * max_da
            sk.ax += dax; sk.ay += day
            sk.vx += sk.ax * dt
            sk.vy += sk.ay * dt
            new_speed = math.hypot(sk.vx, sk.vy)
            if new_speed > cap_speed:
                sk.vx *= cap_speed / new_speed
                sk.vy *= cap_speed / new_speed
            decay = max(0.0, 1.0 - dt * 2.5)
            sk.ix *= decay
            sk.iy *= decay
            prev_x, prev_y = sk.x, sk.y
            sk.x += sk.vx * dt
            sk.y += sk.vy * dt
            # Hard boards + net frame: project inside and kill the
            # normal velocity component (corner-arc normal included),
            # keeping the tangential component so he slides along the
            # boards / around the net instead of pinning or clipping
            # through.  The old clamp only decayed one axis at a time.
            # Swept boards: sample segment midpoint too (corner tunneling)
            mx,my=(prev_x+sk.x)/2,(prev_y+sk.y)/2
            if not (-98.5 <= sk.x <= 98.5 and -41.0 <= sk.y <= 41.0
                    and (-72.0 <= sk.x <= 72.0 or -14.5 <= sk.y <= 14.5)
                    and -98.5 <= mx <= 98.5 and -41.0 <= my <= 41.0
                    and (-72.0 <= mx <= 72.0 or -14.5 <= my <= 14.5)):
                sk.x, sk.y, sk.vx, sk.vy, _h = _collide_boards(
                    sk.x, sk.y, sk.vx, sk.vy, 1.5, 0.0, 0.0)
            if max(abs(prev_x), abs(sk.x)) >= 86.5 and \
                    min(abs(prev_y), abs(sk.y)) <= 5.5:
                margin = 0.9 if sk.role == "G" else PLAYER_RADIUS_FT
                sk.x, sk.y, sk.vx, sk.vy, _h = _sweep_net_player(
                    prev_x, prev_y, sk.x, sk.y, sk.vx, sk.vy, margin,
                    dt=dt)
            if math.hypot(sk.vx, sk.vy) > 0.5:
                # Heading turns on edges, capped per step: raw atan2
                # snapped >0.5 rad in one DT at low speed when
                # separation steering rotated the velocity vector.
                want_h = math.atan2(sk.vy, sk.vx)
                dh = (want_h - sk.heading + math.pi) % (2 * math.pi) \
                    - math.pi
                max_dh = 5.5 * dt
                sk.heading += max(-max_dh, min(max_dh, dh))
            elif sk.pid == st.carrier_id:
                sk.heading = 0.0 if sk.side == "home" else math.pi
            # State expiry / arrival.
            if sk.state == "changing_on" and dist < 5.0:
                sk.state = "skating"
            elif sk.state in ("changing_off", "injured") and (
                    dist < 3.0 or t_end >= sk.state_until):
                sk.state = "bench"  # arrive steering stops him
            elif sk.state not in ("penalty_box", "bench", "changing_off",
                                  "injured") \
                    and t_end >= sk.state_until and sk.state not in (
                        "skating", "goalie"):
                sk.state = "goalie" if sk.role == "G" else "skating"

        # Positional min-distance solver (2 iterations, excl goalies/
        # bench/faceoff states): steering alone left <2.3ft pairs.
        # Beta15 lane B: battle state no longer exempt (corner battles
        # were exactly the stacked pile in footage), the wanted gap
        # widens in a corner, and the carrier takes a small share of
        # the push there instead of anchoring the pile.
        for _ in range(2):  # beta15: a 3rd pass shoved a man into
            # the net frame (accel-cap QA dv 7.6); 2 passes + wider
            # corner want_d keeps the gain without the velocity kill
            for i,a in enumerate(active):
                if a.role=="G" or a.state in ("bench","penalty_box"): continue
                for b in active[i+1:]:
                    if b.role=="G" or b.state in ("bench","penalty_box"): continue
                    if a.state=="faceoff" or b.state=="faceoff": continue
                    corner = (abs(a.x+b.x) > 136.0 and
                              abs(a.y+b.y) > 44.0)
                    want_d = 4.6 if corner else 3.9
                    dx,dy=b.x-a.x,b.y-a.y
                    if dx>want_d or dx<-want_d or dy>want_d or dy<-want_d: continue
                    d=math.hypot(dx,dy)
                    if d>=want_d: continue
                    if d<1e-6: dx,dy,d=1.0,0.0,1.0
                    push=(want_d-d)/2*0.55; ux,uy=dx/d,dy/d
                    wa = 0.3 if (a.pid==st.carrier_id and corner) else \
                        (0.0 if a.pid==st.carrier_id else 1.0)
                    wb = 0.3 if (b.pid==st.carrier_id and corner) else \
                        (0.0 if b.pid==st.carrier_id else 1.0)
                    # Beta15: never solver-push a man into the net
                    # footprint -- the net sweep then kills his whole
                    # normal velocity in one step (accel-cap QA).
                    for sk, sgn, w in ((a, -1.0, wa), (b, 1.0, wb)):
                        nx = sk.x + sgn * ux * push * w
                        ny = sk.y + sgn * uy * push * w
                        if abs(ny) < 5.5 and abs(nx) > abs(sk.x) and \
                                abs(nx) > 82.0:
                            nx = sk.x
                        sk.x, sk.y = nx, ny
                    for sk in (a,b):
                        if not (-98.5<=sk.x<=98.5 and -41.0<=sk.y<=41.0 and (-72.0<=sk.x<=72.0 or -14.5<=sk.y<=14.5)):
                            sk.x,sk.y,sk.vx,sk.vy,_h=_collide_boards(sk.x,sk.y,sk.vx,sk.vy,1.5,0.0,0.0)

    # -- frame assembly -------------------------------------------------------
    def _make_frame(self, st, t):
        # Event-boundary frames (line change / penalty applied at
        # exactly t, no integration step yet) must not show a stale
        # or missing slot assignment (Slice D5).
        self._refresh_formation(st)

        def fin(v, lo, hi):
            # Hot path: values are engine-internal floats; clamp only.
            if v != v or v in (float("inf"), float("-inf")):
                return 0.0
            return lo if v < lo else hi if v > hi else float(v)

        players = []
        on_ice_set = set(st.on_ice["home"]) | set(st.on_ice["away"])
        if st.skater_order is None:
            st.skater_order = sorted(st.skaters, key=str)
        for pid in st.skater_order:
            sk = st.skaters[pid]
            is_goalie = st.goalie.get(sk.side) == pid or sk.role == "G"
            on_ice = pid in on_ice_set or (
                is_goalie and not st.pulled[sk.side] and
                st.goalie.get(sk.side) == pid)
            if not on_ice and sk.state in ("bench",) and \
                    pid not in st.penalty_box:
                continue  # fully off: renderer does not need him
            info = self.roster.get(pid)
            state = sk.state
            if pid == st.carrier_id and state == "skating":
                state = "carrier"
            elif is_goalie and state in ("skating", "penalty_box"):
                # Never in the box and the net at once.
                state = "goalie" if on_ice else state
            vx, vy = fin(sk.vx, -40.0, 40.0), fin(sk.vy, -40.0, 40.0)
            players.append(PlayerFrame(
                pid=pid, side=sk.side, role=sk.role or "F",
                name=(info.name if info else ""),
                number=(info.number if info else None),
                x=fin(sk.x, -110.0, 110.0), y=fin(sk.y, -55.0, 55.0),
                vx=vx, vy=vy, heading=fin(sk.heading, -7.0, 7.0),
                speed=math.hypot(vx, vy),
                target_x=fin(sk.tx, -110.0, 110.0),
                target_y=fin(sk.ty, -55.0, 55.0),
                on_ice=bool(on_ice), state=state, job=sk.job))
        # Carrier-on-ice guarantee at the frame boundary (defense in depth
        # on top of _ensure_on_ice): if the authoritative carrier somehow
        # is not in a unit (e.g. just penalized in the same tick), the
        # frame still lists him on the ice rather than losing him.
        carrier = st.carrier_id
        if carrier is not None and carrier not in st.penalty_box and \
                not any(p.pid == carrier and p.on_ice for p in players):
            sk = st.skaters.get(carrier)
            if sk is not None:
                players = [p for p in players if p.pid != carrier]
                info = self.roster.get(carrier)
                players.append(PlayerFrame(
                    pid=carrier, side=sk.side, role=sk.role or "F",
                    name=(info.name if info else ""),
                    number=(info.number if info else None),
                    x=fin(sk.x, -110.0, 110.0),
                    y=fin(sk.y, -55.0, 55.0),
                    vx=fin(sk.vx, -40.0, 40.0),
                    vy=fin(sk.vy, -40.0, 40.0),
                    heading=fin(sk.heading, -7.0, 7.0),
                    speed=math.hypot(fin(sk.vx, -40.0, 40.0),
                                     fin(sk.vy, -40.0, 40.0)),
                    target_x=fin(sk.tx, -110.0, 110.0),
                    target_y=fin(sk.ty, -55.0, 55.0),
                    on_ice=True, state="carrier",
                    job=sk.job))
                players.sort(key=lambda p: str(p.pid))
        puck_carrier = carrier if st.puck_mode == "carrier" else None
        # Clock: last event's clock minus game time since it (approx. like
        # pbp_visual_sim._game_clock); period from the stream.
        clock = max(0.0, min(1200.0, fin(st.clock, 0.0, 1200.0)
                             - max(0.0, t - fin(st.clock_t, 0.0, 1e9))))
        return Frame(
            t=t, period=_safe_period(st.period) or 1,
            clock_remaining=clock,
            home_score=st.home_score, away_score=st.away_score,
            players=tuple(players),
            puck=PuckFrame(
                x=fin(st.puck_x, -130.0, 130.0),
                y=fin(st.puck_y, -70.0, 70.0),
                vx=fin(st.puck_vx, -120.0, 120.0),
                vy=fin(st.puck_vy, -120.0, 120.0),
                mode=st.puck_mode, carrier_id=puck_carrier,
                flight_kind=st.flight.kind if st.flight else "",
                z=fin(st.puck_z, 0.0, 30.0),
                vz=fin(st.puck_vz, -60.0, 60.0)),
            carrier_id=carrier, possession_side=st.possession_side,
            on_ice_home=tuple(dict.fromkeys(st.on_ice["home"]))[:6],
            on_ice_away=tuple(dict.fromkeys(st.on_ice["away"]))[:6],
            goalie_home=st.goalie["home"], goalie_away=st.goalie["away"],
            goalie_pulled_home=st.pulled["home"],
            goalie_pulled_away=st.pulled["away"],
            phases=(("home", st.phases["home"]), ("away", st.phases["away"])),
            cues=tuple(c for c in st.cues if c.t <= t < c.expires),
            last_event_type=st.last_type, last_event_seq=st.last_seq)
