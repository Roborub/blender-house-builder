"""A floor plan: points joined by walls. No ``bpy``.

Walls that touch or cross share a point, so the plan is always a planar graph.
Every loop of walls encloses a room. A corner between two walls can be rounded: the plan
keeps the sharp corner and a radius, and ``Layout`` turns that into short straight walls.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

Point = tuple[float, float]

MERGE_DISTANCE = 0.01  # Points closer than this are the same point.
INNER_RADIUS = 0.15  # Smallest curve on the inside of a wall, so that trim still fits.
MITRE_LIMIT = 3.0  # Longest outside corner, in half thicknesses, before it is cut off.


@dataclass(frozen=True)
class Wall:
    """A wall between two points, by index. Lengths are metres."""

    a: int
    b: int
    height: float
    thickness: float
    slope: float = 0.0  # Of the roof above, in degrees. 90 is a gable, 0 is up to the roof.


@dataclass(frozen=True)
class Fold:
    """A straight cut in the roof. Its ends and crossings each have a height.

    It runs from wall to wall. An end that is ``loose`` stops where it is.
    """

    points: tuple[tuple[float, float, float], ...]
    loose: tuple[bool, bool] = (False, False)


@dataclass(frozen=True)
class Front:
    """A gable on an outside wall, in front of the slope behind it."""

    spot: Point  # The middle of it, on the wall.
    inward: Point  # Into the house, straight across the wall.
    width: float
    pitch: float  # In degrees.


@dataclass
class Apart:
    """A room with a roof of its own: a place in it, and corners at a height of their own."""

    spot: Point
    tops: dict[int, float] = field(default_factory=dict)


def segment_position(p: Point, a: Point, b: Point) -> tuple[float, float]:
    """Metres along the line a-b to the spot nearest ``p``, and the distance to the line."""
    length = math.dist(a, b)
    dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    x, y = p[0] - a[0], p[1] - a[1]
    return x * dx + y * dy, abs(dx * y - dy * x)


def crossing(a: Point, b: Point, c: Point, d: Point) -> tuple[float, float] | None:
    """Where lines a-b and c-d cross, as fractions of each. None if parallel."""
    rx, ry, sx, sy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    det = rx * sy - ry * sx
    if abs(det) < 1e-9 * math.hypot(rx, ry) * math.hypot(sx, sy) or det == 0:
        return None
    x, y = c[0] - a[0], c[1] - a[1]
    return (x * sy - y * sx) / det, (x * ry - y * rx) / det


def lerp(a: Point, b: Point, t: float) -> Point:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def area(points: list[Point]) -> float:
    """Signed area, positive when the points run counter-clockwise."""
    return sum(
        p[0] * q[1] - q[0] * p[1] for p, q in zip(points, points[1:] + points[:1])
    ) / 2


def contains(points: list[Point], p: Point) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (p[1] - y0) / (y1 - y0) * (x1 - x0):
            inside = not inside
    return inside


@dataclass
class Plan:
    points: list[Point] = field(default_factory=list)
    walls: list[Wall] = field(default_factory=list)
    curves: dict[int, float] = field(default_factory=dict)  # Radius of each rounded corner.
    curve_steps: int = 12  # Straight pieces in a quarter turn.
    tops: dict[int, float] = field(default_factory=dict)  # Corners at a height of their own.
    folds: list[Fold] = field(default_factory=list)
    apart: list[Apart] = field(default_factory=list)  # The other rooms share their roofs.
    fronts: list[Front] = field(default_factory=list)
    sections: list = field(default_factory=list)  # Drawn roofs, see sections.py.
    part: object = None  # For the outline of one section, see section_shape.py.

    @classmethod
    def from_walls(cls, points, walls, curves=None, tops=None, folds=(), apart=(),
                   fronts=()) -> "Plan":
        """Clean up loose walls: merge close points and split walls where they meet."""
        plan = cls()
        for w in walls:
            plan.add_wall(points[w.a], points[w.b], w.height, w.thickness, w.slope)
        used = {i for w in walls for i in (w.a, w.b)}
        plan.curve_at({points[i]: r for i, r in (curves or {}).items() if i in used})
        plan.top_at({points[i]: z for i, z in (tops or {}).items() if i in used})
        plan.folds = list(folds)
        plan.fronts = list(fronts)
        for room in apart:
            plan.apart.append(Apart(room.spot))
            plan.top_at({points[i]: z for i, z in room.tops.items() if i in used}, len(plan.apart))
        return plan

    def tops_of(self, group: int) -> dict[int, float]:
        """The heights of corners for the shared roofs, 0, or for a room with its own."""
        return self.apart[group - 1].tops if group else self.tops

    def curve_at(self, radii: dict[Point, float]) -> None:
        """Round the corners at these points."""
        for place, radius in radii.items():
            for i, p in enumerate(self.points):
                if radius > 0 and math.dist(p, place) < MERGE_DISTANCE:
                    self.curves[i] = radius

    def top_at(self, heights: dict[Point, float], group: int = 0) -> None:
        """Move the tops of the corners at these points."""
        for place, height in heights.items():
            for i, p in enumerate(self.points):
                if math.dist(p, place) < MERGE_DISTANCE:
                    self.tops_of(group)[i] = height

    def copy(self) -> "Plan":
        return Plan(list(self.points), list(self.walls), dict(self.curves), self.curve_steps,
                    dict(self.tops), list(self.folds),
                    [Apart(a.spot, dict(a.tops)) for a in self.apart], list(self.fronts),
                    list(self.sections), self.part)

    def ends(self, wall: Wall) -> tuple[Point, Point]:
        return self.points[wall.a], self.points[wall.b]

    def length(self, wall: Wall) -> float:
        return math.dist(*self.ends(wall))

    def add_wall(self, p: Point, q: Point, height: float, thickness: float,
                 slope: float = 0.0) -> None:
        """Add a wall, connecting it to every wall it touches or crosses."""
        a, b = self._point(p), self._point(q)
        if a == b:
            return
        p, q = self.points[a], self.points[b]
        for w in list(self.walls):
            c, d = self.ends(w)
            hit = crossing(p, q, c, d)
            if hit and 0 < hit[0] < 1 and 0 < hit[1] < 1:
                self._point(lerp(p, q, hit[0]))
        length = math.dist(p, q)
        on_line = []
        for i, point in enumerate(self.points):
            along, away = segment_position(point, p, q)
            if i in (a, b) or (away < MERGE_DISTANCE and 0 < along < length):
                on_line.append((along, i))
        on_line.sort()
        joined = {frozenset((w.a, w.b)) for w in self.walls}
        for (_, i), (_, j) in zip(on_line, on_line[1:]):
            if frozenset((i, j)) not in joined:
                self.walls.append(Wall(i, j, height, thickness, slope))

    def add_point(self, p: Point) -> None:
        """Add a corner, splitting the wall that it is on."""
        self._point(p)

    def resized(self, index: int, height: float, thickness: float) -> "Plan":
        result = self.copy()
        wall = result.walls[index] = replace(self.walls[index], height=height, thickness=thickness)
        for end in (wall.a, wall.b):
            for group in range(len(self.apart) + 1):
                result.tops_of(group).pop(end, None)
        return result

    def sloped(self, indices, slope: float) -> "Plan":
        """The plan with another roof slope above some walls."""
        result = self.copy()
        for i in indices:
            result.walls[i] = replace(self.walls[i], slope=slope)
        return result

    def remove_wall(self, index: int) -> None:
        """Remove a wall, and rejoin any straight wall it had split in two."""
        self.remove_walls({index})

    def remove_walls(self, indices: set[int]) -> None:
        gone = [self.walls[i] for i in sorted(indices)]
        self.walls = [w for i, w in enumerate(self.walls) if i not in indices]
        for i in dict.fromkeys(end for w in gone for end in (w.a, w.b)):
            rest = [w for w in self.walls if i in (w.a, w.b)]
            if len(rest) != 2:
                continue
            first, second = rest
            a = first.a + first.b - i
            b = second.a + second.b - i
            along, away = segment_position(self.points[i], self.points[a], self.points[b])
            same = (first.height, first.thickness, first.slope) == (
                second.height, second.thickness, second.slope)
            straight = away < 1e-3 and 0 < along < math.dist(self.points[a], self.points[b])
            if same and straight:
                self.walls = [w for w in self.walls if w not in rest]
                self.walls.append(replace(first, a=a, b=b))
        used = sorted({i for w in self.walls for i in (w.a, w.b)})
        self.points = [self.points[i] for i in used]
        self.curves = {
            used.index(i): r for i, r in self.curves.items()
            if sum(i in (w.a, w.b) for w in self.walls) > 1
        }
        for group in range(len(self.apart) + 1):
            tops = self.tops_of(group)
            kept = {used.index(i): z for i, z in tops.items() if i in used}
            tops.clear()
            tops.update(kept)
        self.walls = [replace(w, a=used.index(w.a), b=used.index(w.b)) for w in self.walls]

    def bend(self, point: int) -> tuple[int, int, float] | None:
        """The two walls at a corner and the angle of the turn, if it can be rounded."""
        at = [i for i, w in enumerate(self.walls) if point in (w.a, w.b)]
        if len(at) != 2:
            return None
        p = self.points[point]
        (ax, ay), (bx, by) = (
            _away(p, self.points[w.a + w.b - point]) for w in (self.walls[i] for i in at)
        )
        turn = math.pi - math.atan2(abs(ax * by - ay * bx), ax * bx + ay * by)
        if not math.radians(3) < turn < math.radians(177):
            return None
        return at[0], at[1], turn

    def smallest_radius(self, point: int) -> float:
        first, second, _ = self.bend(point)
        thickness = max(self.walls[first].thickness, self.walls[second].thickness)
        return thickness / 2 + INNER_RADIUS

    def room_for_curves(self, wall: int, rounded) -> float:
        """The length that curves can take up on a wall, if these corners are ``rounded``.

        The rest is for its sharp corners, and a bit stays straight next to a curve.
        """
        w = self.walls[wall]
        room = self.length(w) - MERGE_DISTANCE
        for end in (w.a, w.b):
            bend = self.bend(end)
            thickest = max(o.thickness for o in self.walls if end in (o.a, o.b))
            if end in rounded:
                room -= 0.6 * w.thickness * math.tan(math.pi / 8 / self.curve_steps)
            elif bend:
                room -= 0.6 * thickest * math.tan(bend[2] / 2)
            else:
                room -= 1.2 * thickest
        return max(0.0, room)

    def fitting_curves(self) -> dict[int, float]:
        """The radius that each rounded corner really gets, with room for the others."""
        curves = {i: r for i, r in self.curves.items() if self.bend(i)}
        while curves:
            # How far each curve reaches along its walls.
            reach = {i: r * math.tan(self.bend(i)[2] / 2) for i, r in curves.items()}
            result = {}
            for i, radius in curves.items():
                share = 1.0
                for w in self.bend(i)[:2]:
                    other = self.walls[w].a + self.walls[w].b - i
                    total = reach[i] + reach.get(other, 0.0)
                    share = min(share, self.room_for_curves(w, curves) / total)
                if radius * share >= self.smallest_radius(i) - 1e-6:
                    result[i] = radius * share
            if len(result) == len(curves):
                return result
            curves = {i: curves[i] for i in result}  # The others leave more or less room.
        return {}

    def flattened(self) -> tuple["Plan", dict[int, list[int]]]:
        """The plan with every curve made of short straight walls.

        The straight walls keep their numbers. Also returns the walls of each curve.
        """
        curves = self.fitting_curves()
        if not curves:
            return self, {}
        points, walls = list(self.points), list(self.walls)
        pieces = {}
        for i, radius in curves.items():
            first, second, turn = self.bend(i)
            corner = self.points[i]
            d0, d1 = (
                _away(corner, self.points[self.walls[w].a + self.walls[w].b - i])
                for w in (first, second)
            )
            reach = radius * math.tan(turn / 2)
            start = (corner[0] + d0[0] * reach, corner[1] + d0[1] * reach)
            side = math.copysign(1.0, d0[0] * d1[1] - d0[1] * d1[0])
            n = (-d0[1] * side, d0[0] * side)
            centre = (start[0] + n[0] * radius, start[1] + n[1] * radius)
            count = max(2, math.ceil(turn / (math.pi / 2) * self.curve_steps - 1e-6))
            numbers = []
            for k in range(count + 1):
                angle = turn * k / count
                along, out = -math.sin(angle) * radius, -math.cos(angle) * radius
                points.append((centre[0] + d0[0] * along + n[0] * out,
                               centre[1] + d0[1] * along + n[1] * out))
                numbers.append(len(points) - 1)
            for w, end in ((first, numbers[0]), (second, numbers[-1])):
                old = walls[w]
                walls[w] = replace(old, a=end) if old.a == i else replace(old, b=end)
            tallest = max(self.walls[first], self.walls[second], key=lambda w: w.height)
            pieces[i] = list(range(len(walls), len(walls) + count))
            walls += [replace(tallest, a=a, b=b) for a, b in zip(numbers, numbers[1:])]
        return Plan(points, walls), pieces

    def _point(self, p: Point) -> int:
        """The index of the point at ``p``, splitting the wall there if there is one."""
        if self.points:
            i = min(range(len(self.points)), key=lambda i: math.dist(p, self.points[i]))
            if math.dist(p, self.points[i]) < MERGE_DISTANCE:
                return i
        self.points.append((float(p[0]), float(p[1])))
        new = len(self.points) - 1
        for k, w in enumerate(self.walls):
            a, b = self.ends(w)
            along, away = segment_position(p, a, b)
            if away < MERGE_DISTANCE and 0 < along < math.dist(a, b):
                self.walls[k] = replace(w, b=new)
                self.walls.append(replace(w, a=new))
                break
        return new


def _away(p: Point, q: Point) -> Point:
    """The direction from p to q."""
    length = math.dist(p, q)
    return ((q[0] - p[0]) / length, (q[1] - p[1]) / length)


def nearest_wall(plan: Plan, cursor: Point, reach: float) -> int | None:
    """The index of the closest wall within ``reach``."""
    found = []
    for i, w in enumerate(plan.walls):
        a, b = plan.ends(w)
        along, away = segment_position(cursor, a, b)
        if away < max(reach, w.thickness / 2) and 0 <= along <= math.dist(a, b):
            found.append((away, i))
    return min(found)[1] if found else None


@dataclass(frozen=True)
class OutlineEdge:
    """One straight piece of a wall surface, from ``start`` to the next edge's start.

    ``side`` is the wall side it runs along. Ends of walls have none.
    """

    start: Point
    height: float
    side: tuple[int, int] | None = None


@dataclass
class Loop:
    """A walk along wall surfaces that keeps the same space on its left."""

    sides: list[tuple[int, int]]
    centre: list[Point]
    outline: list[OutlineEdge]
    height: float
    component: int

    @property
    def points(self) -> list[Point]:
        return [e.start for e in self.outline]


class Layout:
    """Corners, rooms and outlines worked out from a plan.

    A side ``(w, 0)`` runs along wall ``w`` from a to b, and ``(w, 1)`` runs back.
    ``left[side]`` and ``right[side]`` are the wall's corners where the side starts.

    ``plan`` has its curves made of short walls, which come after the ``straight`` ones
    of the ``source`` plan. ``curves`` lists the short walls for each rounded corner.
    """

    def __init__(self, plan: Plan):
        self.source = plan
        self.gables: dict = {}  # The Gable above a wall, once the roof is known.
        self.lids: list = []  # Where a roof section comes down into the rooms, see lids.py.
        self.straight = len(plan.walls)
        plan, self.curves = plan.flattened()
        self.plan = plan
        self.sheets: list = []  # What was shaped by hand of the roof, see shape.py.
        if plan.walls and (self.source.tops or self.source.folds or self.source.apart):
            from .shape import lower  # It needs layouts itself.

            self.plan = plan = Plan(plan.points, list(plan.walls))
            self.sheets = lower(self)
        self.left: dict[tuple[int, int], Point] = {}
        self.right: dict[tuple[int, int], Point] = {}
        # Wall that carries the extra face where two corners don't meet.
        self.gap_owner: dict[tuple[int, int], tuple[int, int]] = {}
        # The next side counter-clockwise and clockwise around the same point.
        self.after: dict[tuple[int, int], tuple[int, int]] = {}
        self.before: dict[tuple[int, int], tuple[int, int]] = {}

        around: dict[int, list[tuple[int, int]]] = {}
        for i, w in enumerate(plan.walls):
            around.setdefault(w.a, []).append((i, 0))
            around.setdefault(w.b, []).append((i, 1))
        for sides in around.values():
            sides.sort(key=self._angle)
            for s, t in zip(sides, sides[1:] + sides[:1]):
                self.after[s], self.before[t] = t, s
                self._corner(s, t)
        self._check_lengths()

        self.loops = self._find_loops()
        self.rooms = [loop for loop in self.loops if area(loop.centre) > 1e-6]
        self.outsides = [loop for loop in self.loops if area(loop.centre) <= 1e-6]
        self.loop_of = {s: loop for loop in self.loops for s in loop.sides}
        indoors = self.rooms + [o for o in self.outsides if self.enclosing_room(o)]
        self._inside = {s for loop in indoors for s in loop.sides}

    def sheet_over(self, loop: Loop):
        """The sheet that a room reaches up to, if its roof was shaped by hand."""
        p, q = loop.centre[:2]
        n = (p[1] - q[1], q[0] - p[0])
        size = math.hypot(*n) * 100
        spot = ((p[0] + q[0]) / 2 + n[0] / size, (p[1] + q[1]) / 2 + n[1] / size)
        return next((s for s in self.sheets if s.covers(spot)), None)

    def is_inside(self, side) -> bool:
        """Whether a side faces a room, as opposed to the open air."""
        return side in self._inside

    def start(self, side) -> Point:
        w = self.plan.walls[side[0]]
        return self.plan.points[w.b if side[1] else w.a]

    def along_source(self, wall: int, along: float) -> float:
        """A distance along a straight wall, measured from the sharp corner it starts at."""
        a, b = self.plan.ends(self.plan.walls[wall])
        point = lerp(a, b, along / math.dist(a, b))
        return segment_position(point, *self.source.ends(self.source.walls[wall]))[0]

    def direction(self, side) -> Point:
        a, b = self.start(side), self.start((side[0], 1 - side[1]))
        length = math.dist(a, b)
        return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)

    def _angle(self, side) -> float:
        d = self.direction(side)
        return math.atan2(d[1], d[0])

    def _corner(self, s, t):
        """The corner between side ``s`` and the next one counter-clockwise, ``t``."""
        node = self.start(s)
        ds, dt = self.direction(s), self.direction(t)
        hs = self.plan.walls[s[0]].thickness / 2
        ht = self.plan.walls[t[0]].thickness / 2
        cs = (node[0] - ds[1] * hs, node[1] + ds[0] * hs)
        ct = (node[0] + dt[1] * ht, node[1] - dt[0] * ht)
        if s == t:
            self.left[s], self.right[t] = cs, ct
            self.gap_owner[s] = s
            return
        gap = (self._angle(t) - self._angle(s)) % math.tau
        corner = None
        if abs(gap - math.pi) < 1e-6 and abs(hs - ht) < 1e-6:
            corner = cs
        else:
            hit = crossing(cs, (cs[0] + ds[0], cs[1] + ds[1]), ct, (ct[0] + dt[0], ct[1] + dt[1]))
            if hit:
                corner = (cs[0] + ds[0] * hit[0], cs[1] + ds[1] * hit[0])
                far = math.dist(corner, node) > MITRE_LIMIT * max(hs, ht)
                if far and abs(gap - math.pi) < math.radians(30):
                    corner = None  # Nearly straight, with a change of thickness.
                elif far and gap > math.pi:
                    self.left[s], self.right[t] = cs, ct
                    self.gap_owner[s] = s
                    return
        if corner:
            self.left[s] = self.right[t] = corner
            return
        # A step in one straight line. Keep both corners on the thicker wall's end.
        if hs > ht:
            ct = (node[0] - ds[1] * ht, node[1] + ds[0] * ht)
            self.gap_owner[s] = s
        else:
            cs = (node[0] + dt[1] * hs, node[1] - dt[0] * hs)
            self.gap_owner[s] = t
        self.left[s], self.right[t] = cs, ct

    def _check_lengths(self):
        for i in range(len(self.plan.walls)):
            for s, back in (((i, 0), (i, 1)), ((i, 1), (i, 0))):
                a, b, d = self.left[s], self.right[back], self.direction(s)
                if (b[0] - a[0]) * d[0] + (b[1] - a[1]) * d[1] < 1e-3:
                    length = self.plan.length(self.plan.walls[i])
                    raise ValueError(
                        f"The {length:.2f} m wall is too short for the thickness "
                        "and angle of the walls next to it"
                    )

    def _find_loops(self) -> list[Loop]:
        group = list(range(len(self.plan.points)))

        def root(i):
            while group[i] != i:
                i = group[i]
            return i

        for w in self.plan.walls:
            group[root(w.a)] = root(w.b)

        loops, seen = [], set()
        for first in self.after:
            if first in seen:
                continue
            sides, outline = [], []
            s = first
            while s not in seen:
                seen.add(s)
                sides.append(s)
                height = self.plan.walls[s[0]].height
                back = (s[0], 1 - s[1])
                following = self.before[back]
                outline.append(OutlineEdge(self.left[s], height, s))
                if following in self.gap_owner:
                    owner = self.plan.walls[self.gap_owner[following][0]]
                    outline.append(OutlineEdge(self.right[back], owner.height))
                s = following
            heights = [self.plan.walls[w].height for w, _ in sides]
            component = root(self.plan.walls[first[0]].a)
            centre = [self.start(s) for s in sides]
            loops.append(Loop(sides, centre, outline, max(heights), component))
        return loops

    def enclosing_room(self, loop: Loop) -> Loop | None:
        """The room, made of other walls, that this loop stands in."""
        around = [
            r for r in self.rooms
            if r.component != loop.component and contains(r.centre, loop.centre[0])
        ]
        return min(around, key=lambda r: area(r.centre), default=None)

    def without_loose_walls(self) -> "Layout":
        """The layout of only those walls that have a room on one side or the other."""
        keep = [
            w for i, w in enumerate(self.plan.walls)
            if self.loop_of[(i, 0)] is not self.loop_of[(i, 1)]
        ]
        if len(keep) == len(self.plan.walls):
            return self
        return Layout(Plan(self.plan.points, keep))
