"""A floor plan: points joined by walls. No ``bpy``.

Walls that touch or cross share a point, so the plan is always a planar graph.
Every loop of walls encloses a room.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

Point = tuple[float, float]

MERGE_DISTANCE = 0.01  # Points closer than this are the same point.
MITRE_LIMIT = 3.0  # Longest outside corner, in half thicknesses, before it is cut off.


@dataclass(frozen=True)
class Wall:
    """A wall between two points, by index. Lengths are metres."""

    a: int
    b: int
    height: float
    thickness: float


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

    @classmethod
    def from_walls(cls, points, walls) -> "Plan":
        """Clean up loose walls: merge close points and split walls where they meet."""
        plan = cls()
        for w in walls:
            plan.add_wall(points[w.a], points[w.b], w.height, w.thickness)
        return plan

    def copy(self) -> "Plan":
        return Plan(list(self.points), list(self.walls))

    def ends(self, wall: Wall) -> tuple[Point, Point]:
        return self.points[wall.a], self.points[wall.b]

    def length(self, wall: Wall) -> float:
        return math.dist(*self.ends(wall))

    def add_wall(self, p: Point, q: Point, height: float, thickness: float) -> None:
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
                self.walls.append(Wall(i, j, height, thickness))

    def add_point(self, p: Point) -> None:
        """Add a corner, splitting the wall that it is on."""
        self._point(p)

    def resized(self, index: int, height: float, thickness: float) -> "Plan":
        walls = list(self.walls)
        walls[index] = replace(walls[index], height=height, thickness=thickness)
        return Plan(list(self.points), walls)

    def remove_wall(self, index: int) -> None:
        """Remove a wall, and rejoin any straight wall it had split in two."""
        wall = self.walls.pop(index)
        for i in (wall.a, wall.b):
            rest = [w for w in self.walls if i in (w.a, w.b)]
            if len(rest) != 2:
                continue
            first, second = rest
            a = first.a + first.b - i
            b = second.a + second.b - i
            along, away = segment_position(self.points[i], self.points[a], self.points[b])
            same = (first.height, first.thickness) == (second.height, second.thickness)
            straight = away < 1e-3 and 0 < along < math.dist(self.points[a], self.points[b])
            if same and straight:
                self.walls = [w for w in self.walls if w not in rest]
                self.walls.append(replace(first, a=a, b=b))
        used = sorted({i for w in self.walls for i in (w.a, w.b)})
        self.points = [self.points[i] for i in used]
        self.walls = [replace(w, a=used.index(w.a), b=used.index(w.b)) for w in self.walls]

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
    """

    def __init__(self, plan: Plan):
        self.plan = plan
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

    def is_inside(self, side) -> bool:
        """Whether a side faces a room, as opposed to the open air."""
        return side in self._inside

    def start(self, side) -> Point:
        w = self.plan.walls[side[0]]
        return self.plan.points[w.b if side[1] else w.a]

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
