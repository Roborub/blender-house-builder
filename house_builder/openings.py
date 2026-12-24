"""Puts doors and windows on walls and cuts their holes. No ``bpy``.

The walls are generated around the holes, so there is nothing to boolean and nothing
to undo: without the window, the next build makes a whole wall again.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .guides import Mark, face_length, parts, strongest
from .materials import FLOOR, PLASTER
from .meshdata import MeshData
from .opening_mesh import Region, sill_overhang
from .opening_params import DOOR, OpeningParams
from .plan import Layout, Plan, Point, lerp, nearest_wall, segment_position

ON_WALL = 0.05  # How far from a wall's surface an opening still belongs to it.
EDGE = 0.01  # Wall left between a hole and the end or top of its wall.

LOWER_ROOF = 0.25  # Kept free for its thickness.


@dataclass(frozen=True)
class Opening:
    """A door or window at a point on the plan, with its front facing ``front``."""

    params: OpeningParams
    point: Point
    front: Point


@dataclass(frozen=True)
class Gable:
    """The room for openings between the top of a wall and the roof."""

    top: list[Point]  # The underside of the roof, in metres along the wall and up.
    open: bool  # Whether the room behind it reaches up there too.
    ceilings: tuple[float, ...] = ()  # Flat ones that are higher than the wall.
    roof: list[Point] = field(default_factory=list)  # A lower one against the wall.

    def hollow(self, z: float) -> bool:
        """Whether an opening from this height up has no room behind it."""
        return not self.open or any(z >= ceiling - 1e-4 for ceiling in self.ceilings)

    def height(self, u: float) -> float:
        for (u0, z0), (u1, z1) in zip(self.top, self.top[1:]):
            if u0 - 1e-6 <= u <= u1 + 1e-6 and u1 - u0 > 1e-6:
                return z0 + (z1 - z0) * (u - u0) / (u1 - u0)
        return 0.0

    def lowest(self, u0: float, u1: float) -> float:
        """The lowest that the roof is between two places."""
        return min([self.height(u0), self.height(u1), *(z for u, z in self.top if u0 < u < u1)])


@dataclass(frozen=True)
class Placed:
    """An opening on its wall. ``centre`` is in metres along the wall from its start."""

    params: OpeningParams
    wall: int
    centre: float
    front_side: int  # The side of the wall that the front is on: 0 is left, 1 is right.
    problem: str = ""  # Why there is no hole.

    @property
    def z0(self) -> float:
        return 0.0 if self.params.kind == DOOR else self.params.bottom

    @property
    def z1(self) -> float:
        return self.z0 + self.params.height

    def extent(self, side: int, length: float) -> tuple[float, float]:
        """The hole's ends in metres along one side of the wall."""
        u = length - self.centre if side else self.centre
        return u - self.params.width / 2, u + self.params.width / 2

    def cover(self) -> tuple[float, float, float]:
        """What the surround and sill cover past the hole: sideways, below and above."""
        p = self.params
        around = p.casing_width
        if p.has_sill:
            return sill_overhang(p), p.sill_height, around
        return around, 0.0 if p.kind == DOOR else around, around

    def point(self, plan: Plan) -> Point:
        wall = plan.walls[self.wall]
        a, b = plan.ends(wall)
        return lerp(a, b, self.centre / plan.length(wall))

    def front(self, layout: Layout) -> Point:
        d = layout.direction((self.wall, self.front_side))
        return (-d[1], d[0])


def free_length(layout: Layout, wall: int) -> tuple[float, float]:
    """The part of a wall that is clear on both sides, in metres from its start."""
    a = layout.start((wall, 0))
    d = layout.direction((wall, 0))

    def along(p):
        return (p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]

    starts = [along(layout.left[(wall, 0)]), along(layout.right[(wall, 0)])]
    ends = [along(layout.left[(wall, 1)]), along(layout.right[(wall, 1)])]
    return max(starts), min(ends)


def place(layout: Layout, openings: list[Opening]) -> list[Placed | None]:
    """Find each opening's wall. None means that its wall is gone."""
    result: list[Placed | None] = []
    for opening in openings:
        index = nearest_wall(layout.plan, opening.point, ON_WALL)
        curved = index is not None and index >= layout.straight
        if index is None:  # Its part of the wall may be cut off by a curve.
            index = nearest_wall(layout.source, opening.point, ON_WALL)
            curved = True
        if index is None:
            result.append(None)
            continue
        a, b = layout.plan.ends(layout.plan.walls[index])
        d = layout.direction((index, 0))
        left = opening.front[0] * -d[1] + opening.front[1] * d[0]
        placed = Placed(opening.params, index, segment_position(opening.point, a, b)[0],
                        0 if left >= 0 else 1)
        problem = "Doors and windows need a straight wall" if curved else _problem(
            layout, placed, [p for p in result if p and not p.problem])
        result.append(Placed(placed.params, index, placed.centre, placed.front_side, problem))
    return result


def _problem(layout: Layout, placed: Placed, others) -> str:
    wall = layout.plan.walls[placed.wall]
    low, high = free_length(layout, placed.wall)
    u0, u1 = placed.extent(0, 0)
    side, below, above = placed.cover()
    reserve = max(EDGE, side)
    if u0 - reserve < low - 1e-4 or u1 + reserve > high + 1e-4:
        return "It doesn't fit between the ends of the wall"
    if placed.z1 + EDGE > wall.height + 1e-4:
        gable = layout.gables.get(placed.wall)
        if gable is None:
            return "It is taller than the wall"
        if placed.z1 + max(EDGE, above) > gable.lowest(u0 - side, u1 + side) + 1e-4:
            return "It doesn't fit under the roof"
        if not gable.open and placed.z0 - max(EDGE, below) < wall.height - 1e-4:
            return "It goes through the ceiling"
        if any(placed.z0 - below < ceiling - 1e-4 and placed.z1 + above > ceiling + 1e-4
               for ceiling in gable.ceilings):
            return "It goes through the ceiling"
        if gable.roof:
            heights = [replace(gable, top=gable.roof).height(u) for u in (u0 - side, u1 + side)]
            if placed.z1 + above > min(heights) and placed.z0 - below < max(heights) + LOWER_ROOF:
                return "It goes through the lower roof"
    if layout.lids:
        from .lids import top_of

        for shift in (-wall.thickness / 2, wall.thickness / 2):
            top = top_of(layout, placed.wall, shift)
            if top and placed.z1 + max(EDGE, above) > Gable(top, True).lowest(
                    u0 - side, u1 + side) + 1e-4:
                return "It doesn't fit under the roof"
    for other in others:
        if other.wall != placed.wall:
            continue
        v0, v1 = other.extent(0, 0)
        wide, under, over = other.cover()
        apart = (u1 + side <= v0 - wide + 1e-4 or v1 + wide <= u0 - side + 1e-4
                 or placed.z1 + above <= other.z0 - under + 1e-4
                 or other.z1 + over <= placed.z0 - below + 1e-4)
        if not apart:
            return "It overlaps another door or window"
    return ""


def snap_centre(layout: Layout, params: OpeningParams, wall: int, side: int, along: float,
                grid: float, reach: float, marks: list[Mark] = ()) -> float:
    """Where an opening goes when the mouse is ``along`` metres down a side of a wall.

    It stays clear of the wall's ends. The guides, and ``marks``, pull from ``reach`` metres.
    """
    low, high = free_length(layout, wall)
    half = params.width / 2 + max(EDGE, Placed(params, wall, 0, 0).cover()[0])
    if low + half > high - half:
        return (low + high) / 2
    marks = [m for m in [*parts(*face_length(layout, wall, side)), *marks]
             if low + half - 1e-6 <= m.at <= high - half + 1e-6]
    guide = strongest(marks, along, reach)
    if guide is not None:
        return guide
    if grid > 0:
        along = low + round((along - low) / grid) * grid
    return min(max(along, low + half), high - half)


def pick(layout: Layout, placed: list[Placed | None], wall: int, along: float,
         z: float | None = None) -> int | None:
    """The index of the opening at a spot on a wall. Without ``z``, any height."""
    for i, p in enumerate(placed):
        if p and p.wall == wall:
            u0, u1 = p.extent(0, 0)
            if u0 <= along <= u1 and (z is None or p.z0 <= z <= p.z1):
                return i
    return None


def aim(layout: Layout, origin, ray) -> tuple[float, int, float, float | None, int] | None:
    """The wall that a ray hits first: distance, index, metres along, height and side.

    From straight above it hits the top of a wall, which has no height to aim at.
    """
    best = None
    plan = layout.plan
    for i, wall in enumerate(plan.walls):
        length = plan.length(wall)
        for side in (0, 1):
            d = layout.direction((i, 0))
            n = (-d[1], d[0]) if side == 0 else (d[1], -d[0])
            towards = ray[0] * n[0] + ray[1] * n[1]
            if towards > -1e-6:
                continue
            a = plan.points[wall.a]
            start = (origin[0] - a[0]) * n[0] + (origin[1] - a[1]) * n[1] - wall.thickness / 2
            t = -start / towards
            x, y, z = (o + r * t for o, r in zip(origin, ray))
            along = (x - a[0]) * d[0] + (y - a[1]) * d[1]
            gable = layout.gables.get(i)
            top = max(wall.height, gable.height(along)) if gable else wall.height
            hit = t > 0 and 0 <= along <= length and 0 <= z <= top
            if hit and (best is None or t < best[0]):
                best = (t, i, along, z, side)
        if ray[2] < -1e-6:
            t = (wall.height - origin[2]) / ray[2]
            top = (origin[0] + ray[0] * t, origin[1] + ray[1] * t)
            along, away = segment_position(top, *plan.ends(wall))
            if t > 0 and 0 <= along <= length and away <= wall.thickness / 2:
                if best is None or t < best[0]:
                    best = (t, i, along, None, 0)
    return best


# Holes


@dataclass(frozen=True)
class Hole:
    """The outline of an opening on one side of a wall, in metres along and up."""

    outline: list[Point]
    u0: float
    u1: float
    z0: float
    z1: float
    levels: tuple[float, ...]  # Heights where the outline has corners on its box.
    middle: float | None  # Where a curve touches the top or bottom of the box.
    door: bool


def raised(layout: Layout, params: OpeningParams, wall: int, centre: float, z: float,
         grid: float) -> OpeningParams:
    """A window with its middle at height ``z`` in a gable, or as close to that as it fits."""
    gable, top = layout.gables[wall], layout.plan.walls[wall].height
    side, below, above = Placed(params, wall, centre, 0).cover()
    half = params.width / 2 + side
    low = 0.0 if gable.open else top + max(EDGE, below)
    high = gable.lowest(centre - half, centre + half) - max(EDGE, above) - params.height
    bottom = z - params.height / 2
    if grid > 0:
        bottom = round(bottom / grid) * grid
    return replace(params, bottom=round(max(low, min(bottom, high)), 4))


def hole_at(params: OpeningParams, u: float, z: float) -> Hole:
    """The hole for a door or window with its middle at ``u`` and its bottom at ``z``."""
    region = Region.of(params)
    outline = [(x + u, y + z) for x, y in region.outline()]
    levels = (z, region.foot + z, region.spring + z, z + params.height)
    return Hole(outline, u - params.width / 2, u + params.width / 2, z, z + params.height, levels,
                u if region.top is not None else None, params.kind == DOOR)


def holes_on(plan: Plan, placed: list[Placed], side: tuple[int, int]) -> list[Hole]:
    length = plan.length(plan.walls[side[0]])
    result = []
    for p in placed:
        if p.wall != side[0] or p.problem:
            continue
        result.append(hole_at(p.params, sum(p.extent(side[1], length)) / 2, p.z0))
    return sorted(result, key=lambda h: h.u0)


def _levels(holes: list[Hole], low: float, high: float) -> list[float]:
    levels = sorted({low, high} | {z for h in holes for z in h.levels if low < z < high})
    return [z for i, z in enumerate(levels) if i == 0 or z - levels[i - 1] > 1e-6]


def columns(holes: list[Hole]) -> list[float]:
    """Where the upright lines between a wall's faces go."""
    us = sorted({u for h in holes for u in (h.u0, h.u1, h.middle) if u is not None})
    return [u for i, u in enumerate(us) if i == 0 or u - us[i - 1] > 1e-6]


def wall_side(mesh: MeshData, at, holes: list[Hole], ends, low, high, end_levels, normal,
              material: str) -> None:
    """One side of a wall with holes in it, mostly as a grid of four-cornered faces.

    ``at(u, z)`` gives a point on the side. ``end_levels`` are the heights where the
    neighbouring faces have corners, at the start and at the end.
    """
    zs = _levels(holes, low, high)
    us = columns(holes)
    island = mesh.new_island()

    def add(points):
        mesh.face([at(*p) for p in points], normal, material, island)

    first, last = ([z for z in levels if low < z < high] for levels in end_levels)
    inner = zs[1:-1]
    add([(ends[0], low), (us[0], low), *((us[0], z) for z in inner), (us[0], high),
         (ends[0], high), *((ends[0], z) for z in sorted(first, reverse=True))])
    add([(us[-1], low), (ends[1], low), *((ends[1], z) for z in sorted(last)), (ends[1], high),
         (us[-1], high), *((us[-1], z) for z in reversed(inner))])
    for u0, u1 in zip(us, us[1:]):
        u = (u0 + u1) / 2
        for z0, z1 in zip(zs, zs[1:]):
            z = (z0 + z1) / 2
            if not any(h.u0 < u < h.u1 and h.z0 < z < h.z1 for h in holes):
                add([(u0, z0), (u1, z0), (u1, z1), (u0, z1)])
    for hole in holes:
        if hole.middle is not None:
            for fan in _corner_fans(hole, inner):
                add(fan)


def _corner_fans(hole: Hole, levels):
    """Fill the corners between a curved outline and its box."""
    n = len(hole.outline)
    for u, direction in ((hole.u0, -1), (hole.u1, 1)):
        for z in (hole.z0, hole.z1):
            if any(math.dist((u, z), p) < 1e-6 for p in hole.outline):
                continue
            # The outline between where it leaves the box's side and where it touches the top.
            curve = [
                p for p in hole.outline
                if (p[0] - hole.middle) * direction >= -1e-6 and _beyond(p[1], z, hole)
            ]
            curve.sort(key=lambda p: abs(p[1] - z), reverse=True)
            if len(curve) < 2 or n < 5:
                continue
            start = curve[0][1]
            between = sorted((v for v in levels if min(start, z) + 1e-6 < v < max(start, z) - 1e-6),
                             key=lambda v: abs(v - z))
            yield [(u, z), *((u, v) for v in between), curve[0], curve[1]]
            for a, b in zip(curve[1:], curve[2:]):
                yield [(u, z), a, b]


def _beyond(z: float, corner: float, hole: Hole) -> bool:
    """Whether a height lies on the curve next to the box's top or bottom."""
    if corner == hole.z1:
        return z >= hole.levels[2] - 1e-6
    return z <= hole.levels[1] + 1e-6


def reveal(mesh: MeshData, front, back, holes: list[Hole], low, high, along,
           material: str = PLASTER, floor_material: str = FLOOR) -> None:
    """The faces that line each hole, from one side of the wall to the other."""
    zs = _levels(holes, low, high)
    for hole in holes:
        points = []
        for a, b in zip(hole.outline, hole.outline[1:] + hole.outline[:1]):
            points.append(a)
            between = []
            if abs(a[0] - b[0]) < 1e-6:
                between = [(a[0], z) for z in zs if min(a[1], b[1]) + 1e-6 < z < max(a[1], b[1]) - 1e-6]
            elif abs(a[1] - b[1]) < 1e-6 and hole.middle is not None:
                if min(a[0], b[0]) + 1e-6 < hole.middle < max(a[0], b[0]) - 1e-6:
                    between = [(hole.middle, a[1])]
            points += sorted(between, key=lambda p: math.dist(a, p))
        for a, b in zip(points, points[1:] + points[:1]):
            du, dz = b[0] - a[0], b[1] - a[1]
            inwards = (-dz * along[0], -dz * along[1], du)
            floor = hole.door and max(a[1], b[1]) < hole.z0 + 1e-6
            mesh.face([front(*a), front(*b), back(*b), back(*a)], inwards,
                      floor_material if floor else material)
