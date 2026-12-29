"""NHL rink geometry in feet -- single source of truth for ice markings.

Pure stdlib, no rendering and no simulation state.  Every dimension here is
traced to the NHL Official Rules (Rule 1 Rink, Rule 2 Goal Posts and Nets,
Rule 3 Benches); see ``docs/RINK_GEOMETRY.md`` for the citation table and
for the handful of presentation-only sizes (bench depth, penalty-box
length, top-down glass) that the rulebook does not fix.

Coordinate system (matches ``pbp_visual_sim`` so integration is a drop-in):

* ``x`` runs the length of the rink: 0 at the left end boards, 200 at the
  right end boards.  The left goal line is at x=11, the right at x=189.
* ``y`` runs across the rink: 0 at the top side boards, 85 at the bottom
  side boards (screen orientation, y grows downward).  Center ice is
  (100, 42.5).
* All units are feet unless a name says otherwise (``_IN`` = inches).

Zone arithmetic, verified against Rule 1.5 (this is the part people get
wrong): the blue lines are drawn 64 ft out from the goal lines *to the
outside edge of the 1-ft-wide line*.  So the left blue line occupies
x in [74, 75] and the right occupies x in [125, 126].  Hence

    11 (behind net) + 64 (goal line to far edge of blue) = 75 ft end zone
    50 ft neutral zone (between the inner edges of the blue lines)
    11 + 64 + 50 + 64 + 11 = 200 ft

i.e. the zones are 75 / 50 / 75 boards-to-boards, *not* 64 / 50 / 64.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, NamedTuple, Tuple

__all__ = [
    "Point", "Rect", "Segment",
    "RINK_LENGTH_FT", "RINK_WIDTH_FT", "CORNER_RADIUS_FT", "CENTER",
    "GOAL_LINE_X", "BLUE_LINE_SPANS", "CENTER_LINE_X", "CENTER_LINE_SPAN",
    "END_ZONE_DEPTH_FT", "NEUTRAL_ZONE_DEPTH_FT", "GOAL_TO_BLUE_FT",
    "BEHIND_NET_FT", "FACEOFF_CIRCLE_RADIUS_FT", "END_FACEOFF_SPOTS",
    "NEUTRAL_FACEOFF_SPOTS", "CENTER_FACEOFF_SPOT", "ALL_FACEOFF_SPOTS",
    "CREASE_RADIUS_FT", "REFEREE_CREASE_RADIUS_FT",
    "GOAL_WIDTH_FT", "GOAL_HEIGHT_FT", "NET_DEPTH_FT",
    "BOARDS_HEIGHT_IN", "GLASS_END_FT", "GLASS_SIDE_FT",
    "PLAYERS_BENCH_LENGTH_FT",
    "outline_points", "is_on_ice", "clamp_to_ice", "zone_of_x",
    "vertical_line_ice_span", "mirror_x", "mirror_y", "mirror_point",
    "hash_marks", "restraint_lines", "crease_primitives",
    "crease_outline_points", "trapezoid_polygon", "trapezoid_lines",
    "net_footprint", "goal_posts", "referee_crease_arc_points",
    "bench_layout", "BenchBox",
]


class Point(NamedTuple):
    x: float
    y: float


class Rect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def center(self) -> Point:
        return Point((self.x0 + self.x1) / 2.0, (self.y0 + self.y1) / 2.0)


class Segment(NamedTuple):
    a: Point
    b: Point

    @property
    def length(self) -> float:
        return math.hypot(self.b.x - self.a.x, self.b.y - self.a.y)


# ---------------------------------------------------------------------------
# Rule 1.2 -- dimensions
# ---------------------------------------------------------------------------
RINK_LENGTH_FT = 200.0
RINK_WIDTH_FT = 85.0
CORNER_RADIUS_FT = 28.0
CENTER = Point(100.0, 42.5)
CENTER_Y = 42.5

# Rule 1.3 -- boards and glass (heights; top-down renderer shows footprint)
BOARDS_HEIGHT_IN = 42.0          # ideal; rule allows 40-48
BOARDS_HEIGHT_RANGE_IN = (40.0, 48.0)
GLASS_END_FT = 8.0               # above boards at each end
GLASS_SIDE_FT = 6.0              # minimum above boards along the sides

# ---------------------------------------------------------------------------
# Rule 1.5 -- lines
# ---------------------------------------------------------------------------
BEHIND_NET_FT = 11.0             # end boards -> goal line
GOAL_LINE_WIDTH_FT = 2.0 / 12.0  # 2 in
BLUE_LINE_WIDTH_FT = 1.0         # 12 in
CENTER_LINE_WIDTH_FT = 1.0       # 12 in
GOAL_TO_BLUE_FT = 64.0           # goal line -> outside edge of blue line

GOAL_LINE_X = (11.0, 189.0)      # left, right (center of the 2-in line)
# Blue lines as (near_edge, far_edge) measured from the nearest goal:
# left line x in [74, 75], right line x in [125, 126].
BLUE_LINE_SPANS = ((74.0, 75.0), (125.0, 126.0))
CENTER_LINE_X = 100.0
CENTER_LINE_SPAN = (99.5, 100.5)

END_ZONE_DEPTH_FT = 75.0         # end boards -> far edge of blue line
NEUTRAL_ZONE_DEPTH_FT = 50.0     # inner edge to inner edge of blue lines

# Rule 1.6 zone boundaries are the far edges of the blue lines: a puck is
# not in the neutral zone until it has completely crossed the blue line.
_LEFT_ZONE_END_X = BLUE_LINE_SPANS[0][1]    # 75
_RIGHT_ZONE_START_X = BLUE_LINE_SPANS[1][0]  # 125

# ---------------------------------------------------------------------------
# Rule 1.7 -- goal crease / referee's crease
# ---------------------------------------------------------------------------
CREASE_RADIUS_FT = 6.0
CREASE_LINE_WIDTH_FT = 2.0 / 12.0
CREASE_SIDE_OFFSET_FT = 4.0      # 1 ft outside each post (posts at +/-3)
CREASE_SIDE_LENGTH_FT = 4.5      # 4'6" straight side lines
CREASE_NOTCH_FROM_GOAL_FT = 4.0
CREASE_NOTCH_LENGTH_FT = 5.0 / 12.0
REFEREE_CREASE_RADIUS_FT = 10.0

# ---------------------------------------------------------------------------
# Rule 1.8 -- goalkeeper's restricted area (trapezoid)
# ---------------------------------------------------------------------------
# Lines start 8 ft from each post on the goal line (22 ft apart, since the
# posts are 6 ft apart) and reach the end boards 11 ft from each post
# (28 ft apart).
TRAPEZOID_GOAL_LINE_HALF_WIDTH_FT = 11.0
TRAPEZOID_BOARDS_HALF_WIDTH_FT = 14.0
TRAPEZOID_LINE_WIDTH_FT = 2.0 / 12.0

# ---------------------------------------------------------------------------
# Rule 1.9 -- face-off spots and circles
# ---------------------------------------------------------------------------
FACEOFF_CIRCLE_RADIUS_FT = 15.0
FACEOFF_CIRCLE_LINE_WIDTH_FT = 2.0 / 12.0
CENTER_SPOT_DIAMETER_FT = 1.0    # 12 in, blue
SPOT_DIAMETER_FT = 2.0           # end-zone and neutral-zone spots, red
SPOT_CAP_INSET_FT = 3.0 / 12.0   # white caps: lines 3 in from each end
END_SPOT_FROM_GOAL_LINE_FT = 20.0
SPOT_OFFSET_FROM_CENTER_FT = 22.0   # end spots: 22 ft either side
NEUTRAL_SPOT_FROM_BLUE_FT = 5.0     # from the inner edge of the blue line
NEUTRAL_SPOTS_APART_FT = 44.0

# Hash marks (Rule 1.9): at the outer edge of both sides of each end-zone
# circle, parallel to the goal line, 2 ft long, 5'7" apart.
HASH_LENGTH_FT = 2.0
HASH_SEPARATION_FT = 5.0 + 7.0 / 12.0   # centerline to centerline
HASH_LINE_WIDTH_FT = 2.0 / 12.0

# "L" restraint lines (Rule 1.9): 1 ft away from the outer edge of the
# spot, parallel to the side boards, 4 ft long, 18 in apart; at the end
# nearest the spot a line parallel to the end boards extends 2'10".
RESTRAINT_GAP_FROM_SPOT_FT = 1.0
RESTRAINT_LONG_LEG_FT = 4.0
RESTRAINT_SEPARATION_FT = 18.0 / 12.0   # centerline to centerline
RESTRAINT_SHORT_LEG_FT = 2.0 + 10.0 / 12.0

CENTER_FACEOFF_SPOT = CENTER
# y = 42.5 -/+ 22 -> 20.5 (top) and 64.5 (bottom)
END_FACEOFF_SPOTS: Dict[str, Point] = {
    "left_top": Point(31.0, 20.5),
    "left_bottom": Point(31.0, 64.5),
    "right_top": Point(169.0, 20.5),
    "right_bottom": Point(169.0, 64.5),
}
# 5 ft into the neutral zone from each blue line's inner edge (75 / 125),
# 44 ft apart across the width (same y as the end spots).
NEUTRAL_FACEOFF_SPOTS: Dict[str, Point] = {
    "left_top": Point(80.0, 20.5),
    "left_bottom": Point(80.0, 64.5),
    "right_top": Point(120.0, 20.5),
    "right_bottom": Point(120.0, 64.5),
}
ALL_FACEOFF_SPOTS: Dict[str, Point] = {
    "center": CENTER_FACEOFF_SPOT,
    **{f"end_{k}": v for k, v in END_FACEOFF_SPOTS.items()},
    **{f"neutral_{k}": v for k, v in NEUTRAL_FACEOFF_SPOTS.items()},
}

# ---------------------------------------------------------------------------
# Rule 2 -- goal posts and nets
# ---------------------------------------------------------------------------
GOAL_WIDTH_FT = 6.0              # inside face to inside face of posts
GOAL_HEIGHT_FT = 4.0
NET_DEPTH_FT = 40.0 / 12.0       # 40 in base depth (rulebook diagram, p. v)
POST_DIAMETER_FT = (2.0 + 3.0 / 8.0) / 12.0  # 2-3/8 in OD tube (diagram)

# ---------------------------------------------------------------------------
# Rule 3 -- benches
# ---------------------------------------------------------------------------
PLAYERS_BENCH_LENGTH_FT = 24.0   # "should be" 24 ft, seats >= 14 per team
PLAYERS_BENCH_MIN_SEATS = 14
PENALTY_BENCH_MIN_SEATS = 10     # total, incl. off-ice officials
PENALTY_GLASS_ABOVE_BOARDS_FT = 5.0
# Presentation-only (rulebook fixes placement/capacity, not these sizes):
BENCH_DEPTH_FT = 5.8             # how far benches project off the boards
BENCH_GAP_FROM_BOARDS_FT = 1.2   # boards + glass footprint strip
PENALTY_BOX_LENGTH_FT = 15.0
TIMEKEEPER_LENGTH_FT = 6.0


# ---------------------------------------------------------------------------
# Outline / containment
# ---------------------------------------------------------------------------
def outline_points(inset: float = 0.0, corner_steps: int = 16) -> List[Point]:
    """Rounded-rectangle outline of the ice.

    ``inset > 0`` shrinks toward center ice; ``inset < 0`` expands outward
    (boards / glass footprints).  Points run clockwise from the top edge.
    """
    if corner_steps < 1:
        raise ValueError("corner_steps must be >= 1")
    if not math.isfinite(inset):
        raise ValueError("inset must be finite")
    r = CORNER_RADIUS_FT - inset
    if r <= 0:
        raise ValueError("inset must be smaller than the corner radius")
    x0, y0 = inset, inset
    x1, y1 = RINK_LENGTH_FT - inset, RINK_WIDTH_FT - inset
    corners = [
        (x1 - r, y0 + r, -90.0, 0.0),    # top-right
        (x1 - r, y1 - r, 0.0, 90.0),     # bottom-right
        (x0 + r, y1 - r, 90.0, 180.0),   # bottom-left
        (x0 + r, y0 + r, 180.0, 270.0),  # top-left
    ]
    pts: List[Point] = []
    for cx, cy, a0, a1 in corners:
        for i in range(corner_steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / corner_steps)
            pts.append(Point(cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _corner_centers() -> Tuple[Tuple[float, float], ...]:
    r = CORNER_RADIUS_FT
    return ((r, r), (RINK_LENGTH_FT - r, r),
            (r, RINK_WIDTH_FT - r), (RINK_LENGTH_FT - r, RINK_WIDTH_FT - r))


def _sanitize_margin(margin: float) -> float:
    """Margin clamped to the meaningful range [0, half width].

    A negative margin would expand the ice past the boards and a margin
    past half the width inverts the clamp ranges; neither is a legal
    erosion of the rink, so both saturate instead of producing points
    off the ice.  NaN saturates to 0 for clamping (``is_on_ice`` rejects
    it separately)."""
    if math.isnan(margin):
        return 0.0
    return min(RINK_WIDTH_FT / 2.0, max(0.0, margin))


def is_on_ice(x: float, y: float, margin: float = 0.0) -> bool:
    """True if (x, y) is on the legal ice surface (rounded corners)."""
    if math.isnan(margin):
        return False
    margin = _sanitize_margin(margin)
    eps = 1e-9      # boundary points stay on the ice despite fp rounding
    if not (margin - eps <= x <= RINK_LENGTH_FT - margin + eps
            and margin - eps <= y <= RINK_WIDTH_FT - margin + eps):
        return False
    r = CORNER_RADIUS_FT - margin
    for cx, cy in _corner_centers():
        in_x = x < cx if cx < CENTER.x else x > cx
        in_y = y < cy if cy < CENTER_Y else y > cy
        if in_x and in_y and math.hypot(x - cx, y - cy) > r + eps:
            return False
    return True


def clamp_to_ice(x: float, y: float, margin: float = 0.0) -> Point:
    """Project (x, y) onto the ice, respecting the 28-ft rounded corners.

    Degenerate inputs saturate rather than propagate: margin is clamped
    to [0, 42.5] and a NaN coordinate falls back to center ice on that
    axis, so the result is always a finite point on the ice."""
    margin = _sanitize_margin(margin)
    if math.isnan(x):
        x = CENTER.x
    if math.isnan(y):
        y = CENTER_Y
    x = min(RINK_LENGTH_FT - margin, max(margin, x))
    y = min(RINK_WIDTH_FT - margin, max(margin, y))
    r = CORNER_RADIUS_FT - margin
    for cx, cy in _corner_centers():
        in_x = x < cx if cx < CENTER.x else x > cx
        in_y = y < cy if cy < CENTER_Y else y > cy
        if in_x and in_y:
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            if d > r:
                s = r / d if d else 0.0
                x, y = cx + dx * s, cy + dy * s
    return Point(x, y)


def zone_of_x(x: float) -> str:
    """'left_end' | 'neutral' | 'right_end' for a rink x coordinate.

    Boundaries are the far edges of the blue lines (75 and 125): the blue
    line itself belongs to the end zone it guards, which is how offside
    and icing judge it.  Map to defending/attacking via which goal a team
    defends (Rule 1.6).
    """
    if x < _LEFT_ZONE_END_X:
        return "left_end"
    if x > _RIGHT_ZONE_START_X:
        return "right_end"
    return "neutral"


def vertical_line_ice_span(x: float) -> Tuple[float, float]:
    """(y_top, y_bottom) where a vertical line at x meets the boards.

    Full width (0, 85) between the corner arcs; shorter near the ends --
    e.g. the goal lines at x=11/189 span y in about [5.75, 79.25].
    """
    if not 0.0 <= x <= RINK_LENGTH_FT:
        raise ValueError(f"x={x} is off the rink")
    r = CORNER_RADIUS_FT
    dx = min(x, RINK_LENGTH_FT - x)
    if dx >= r:
        return (0.0, RINK_WIDTH_FT)
    dy = math.sqrt(r * r - (r - dx) ** 2)
    return (r - dy, RINK_WIDTH_FT - r + dy)


def mirror_x(x: float) -> float:
    return RINK_LENGTH_FT - x


def mirror_y(y: float) -> float:
    return RINK_WIDTH_FT - y


def mirror_point(p: Point) -> Point:
    return Point(mirror_x(p.x), mirror_y(p.y))


# ---------------------------------------------------------------------------
# Face-off markings
# ---------------------------------------------------------------------------
def hash_marks(spot: Point) -> List[Segment]:
    """The four hash marks around one end-zone face-off circle.

    A pair on each side of the circle (toward the side boards and toward
    center ice), each line parallel to the goal line, starting at the
    circle's outer edge and extending 2 ft outward; the two lines of a
    pair are 5'7" apart (centerline to centerline).
    """
    segs: List[Segment] = []
    half = HASH_SEPARATION_FT / 2.0
    # y of the circle edge at the hash marks' x offset
    edge_dy = math.sqrt(FACEOFF_CIRCLE_RADIUS_FT ** 2 - half ** 2)
    for side in (-1.0, 1.0):            # top / bottom of the circle
        y_inner = spot.y + side * edge_dy
        y_outer = y_inner + side * HASH_LENGTH_FT
        for dx in (-half, half):
            segs.append(Segment(Point(spot.x + dx, y_inner),
                                Point(spot.x + dx, y_outer)))
    return segs


def restraint_lines(spot: Point) -> List[Segment]:
    """The four "L" restraint lines around one end-zone face-off spot.

    One L per quadrant.  The long leg (4 ft, parallel to the side boards)
    starts 1 ft from the spot's outer edge -- 2 ft from spot center, the
    spot being 2 ft across -- and runs outward; the pair of long legs on
    each side is 18 in apart.  The short leg (2'10", parallel to the end
    boards) turns outward at the end nearest the spot.
    """
    segs: List[Segment] = []
    x_start = SPOT_DIAMETER_FT / 2.0 + RESTRAINT_GAP_FROM_SPOT_FT  # 2 ft
    y_off = RESTRAINT_SEPARATION_FT / 2.0                          # 0.75 ft
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            corner = Point(spot.x + sx * x_start, spot.y + sy * y_off)
            segs.append(Segment(
                corner,
                Point(spot.x + sx * (x_start + RESTRAINT_LONG_LEG_FT),
                      corner.y)))
            segs.append(Segment(
                corner,
                Point(corner.x,
                      spot.y + sy * (y_off + RESTRAINT_SHORT_LEG_FT))))
    return segs


# ---------------------------------------------------------------------------
# Creases, trapezoid, nets
# ---------------------------------------------------------------------------
def _end_sign(side: str) -> Tuple[float, float]:
    """(goal_line_x, direction toward center ice) for 'left' / 'right'."""
    if side == "left":
        return GOAL_LINE_X[0], 1.0
    if side == "right":
        return GOAL_LINE_X[1], -1.0
    raise ValueError(f"side must be 'left' or 'right', got {side!r}")


def goal_posts(side: str) -> Tuple[Point, Point]:
    """Inside-face post positions (top, bottom) on the goal line."""
    gx, _ = _end_sign(side)
    half = GOAL_WIDTH_FT / 2.0
    return (Point(gx, CENTER_Y - half), Point(gx, CENTER_Y + half))


def net_footprint(side: str) -> Rect:
    """Top-down footprint of the goal frame behind the goal line.

    6 ft wide (post to post) by 40 in deep.  Real frames taper toward the
    top; the base footprint is what matters on the ice.
    """
    gx, direction = _end_sign(side)
    back_x = gx - direction * NET_DEPTH_FT
    half = GOAL_WIDTH_FT / 2.0
    return Rect(min(gx, back_x), CENTER_Y - half,
                max(gx, back_x), CENTER_Y + half)


def crease_primitives(side: str) -> Dict[str, object]:
    """Exact Rule 1.7 pieces: side lines, notches, and the 6-ft arc.

    Note the rulebook's own small inconsistency: the straight sides run
    4'6" at y = center +/- 4, but a 6-ft-radius arc centered on the goal
    line reaches y = center +/- 4 at only 4.472 ft out.  Both are exposed
    as written; ``crease_outline_points`` joins them with a 1/3-inch jog
    that is invisible at any rink scale.
    """
    gx, d = _end_sign(side)
    sides, notches = [], []
    for sy in (-1.0, 1.0):
        y = CENTER_Y + sy * CREASE_SIDE_OFFSET_FT
        sides.append(Segment(Point(gx, y),
                             Point(gx + d * CREASE_SIDE_LENGTH_FT, y)))
        notch_x = gx + d * CREASE_NOTCH_FROM_GOAL_FT
        notches.append(Segment(
            Point(notch_x, y),
            Point(notch_x, y - sy * CREASE_NOTCH_LENGTH_FT)))
    return {
        "side_lines": sides,
        "notches": notches,
        "arc_center": Point(gx, CENTER_Y),
        "arc_radius": CREASE_RADIUS_FT,
    }


def crease_outline_points(side: str, arc_steps: int = 24) -> List[Point]:
    """Closed polygon of the light-blue crease area (for filling)."""
    gx, d = _end_sign(side)
    off = CREASE_SIDE_OFFSET_FT
    # Arc endpoints where the 6-ft circle crosses y = center +/- 4.
    arc_dx = math.sqrt(CREASE_RADIUS_FT ** 2 - off ** 2)
    a_max = math.atan2(off, arc_dx)
    pts = [Point(gx, CENTER_Y - off),
           Point(gx + d * CREASE_SIDE_LENGTH_FT, CENTER_Y - off),
           Point(gx + d * arc_dx, CENTER_Y - off)]
    for i in range(1, arc_steps):
        a = -a_max + 2.0 * a_max * i / arc_steps
        pts.append(Point(gx + d * CREASE_RADIUS_FT * math.cos(a),
                         CENTER_Y + CREASE_RADIUS_FT * math.sin(a)))
    pts.append(Point(gx + d * arc_dx, CENTER_Y + off))
    pts.append(Point(gx + d * CREASE_SIDE_LENGTH_FT, CENTER_Y + off))
    pts.append(Point(gx, CENTER_Y + off))
    return pts


def trapezoid_lines(side: str) -> Tuple[Segment, Segment]:
    """The two red lines bounding the goalkeeper's restricted area."""
    gx, d = _end_sign(side)
    boards_x = gx - d * BEHIND_NET_FT   # 0 (left) or 200 (right)
    segs = []
    for sy in (-1.0, 1.0):
        segs.append(Segment(
            Point(gx, CENTER_Y + sy * TRAPEZOID_GOAL_LINE_HALF_WIDTH_FT),
            Point(boards_x, CENTER_Y + sy * TRAPEZOID_BOARDS_HALF_WIDTH_FT)))
    return (segs[0], segs[1])


def trapezoid_polygon(side: str) -> List[Point]:
    """Closed trapezoid area behind the net (22 ft -> 28 ft wide)."""
    top, bottom = trapezoid_lines(side)
    return [top.a, top.b, bottom.b, bottom.a]


def referee_crease_arc_points(penalty_side: str = "bottom",
                              steps: int = 32) -> List[Point]:
    """10-ft-radius semicircle in front of the penalty timekeeper's seat.

    ``penalty_side`` is the side boards the penalty bench sits behind
    ('top' y=0 or 'bottom' y=85); the arc bulges into the ice at center.
    """
    if penalty_side == "bottom":
        cy, sign = RINK_WIDTH_FT, -1.0
    elif penalty_side == "top":
        cy, sign = 0.0, 1.0
    else:
        raise ValueError(f"penalty_side must be 'top' or 'bottom', "
                         f"got {penalty_side!r}")
    pts = []
    for i in range(steps + 1):
        a = math.pi * i / steps            # 0..pi
        pts.append(Point(CENTER.x + REFEREE_CREASE_RADIUS_FT * math.cos(a),
                         cy + sign * REFEREE_CREASE_RADIUS_FT * math.sin(a)))
    return pts


# ---------------------------------------------------------------------------
# Benches (Rule 3) -- placement is rule, depth/lengths partly presentation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BenchBox:
    kind: str        # 'players' | 'penalty' | 'timekeeper'
    label: str
    rect: Rect
    doors_x: Tuple[float, ...] = ()   # door center x positions (players)


def bench_layout(players_side: str = "top") -> List[BenchBox]:
    """Players' benches on one side, penalty benches across the ice.

    Rule 3.1: both players' benches on the same side, as near center as
    possible, uniform/mirrored, two doors each, should be 24 ft long.
    They are laid out flanking center ice inside the neutral zone
    (75.5-99.5 and 100.5-124.5).  Rule 3.2: separate penalty benches on
    opposite sides of the timekeeper's area, directly across from the
    players' benches, in the neutral zone; their length is not fixed by
    the rulebook (15 ft each here, presentation only).

    Coordinates may fall outside the ice (y < 0 or y > 85); that is the
    point -- benches sit behind the boards/glass.
    """
    if players_side not in ("top", "bottom"):
        raise ValueError(f"players_side must be 'top' or 'bottom', "
                         f"got {players_side!r}")
    gap = BENCH_GAP_FROM_BOARDS_FT
    depth = BENCH_DEPTH_FT

    def strip(side: str) -> Tuple[float, float]:
        if side == "top":
            return (-(gap + depth), -gap)
        return (RINK_WIDTH_FT + gap, RINK_WIDTH_FT + gap + depth)

    py0, py1 = strip(players_side)
    penalty_side = "bottom" if players_side == "top" else "top"
    by0, by1 = strip(penalty_side)

    half_len = PLAYERS_BENCH_LENGTH_FT / 2.0
    boxes: List[BenchBox] = []
    for label, cx in (("HOME BENCH", CENTER.x - 0.5 - half_len),
                      ("AWAY BENCH", CENTER.x + 0.5 + half_len)):
        rect = Rect(cx - half_len, py0, cx + half_len, py1)
        # Mirrored doors: near each end of the bench.
        doors = (rect.x0 + 3.0, rect.x1 - 3.0)
        boxes.append(BenchBox("players", label, rect, doors))

    tk_half = TIMEKEEPER_LENGTH_FT / 2.0
    for label, x1 in (("PENALTY", CENTER.x - tk_half),
                      ("PENALTY", CENTER.x + tk_half + PENALTY_BOX_LENGTH_FT)):
        rect = Rect(x1 - PENALTY_BOX_LENGTH_FT, by0, x1, by1)
        boxes.append(BenchBox("penalty", label, rect))
    boxes.append(BenchBox(
        "timekeeper", "TIMEKEEPER",
        Rect(CENTER.x - tk_half, by0, CENTER.x + tk_half, by1)))
    return boxes


def iter_all_segments() -> Iterable[Segment]:
    """Every straight painted segment (hashes, L lines, crease, trapezoid)."""
    for spot in END_FACEOFF_SPOTS.values():
        yield from hash_marks(spot)
        yield from restraint_lines(spot)
    for side in ("left", "right"):
        prim = crease_primitives(side)
        yield from prim["side_lines"]      # type: ignore[union-attr]
        yield from prim["notches"]         # type: ignore[union-attr]
        yield from trapezoid_lines(side)
