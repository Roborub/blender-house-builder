"""Moves walls and corners of a plan, with the doors and windows on them. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .guides import nearest
from .openings import Opening
from .plan import MERGE_DISTANCE, Apart, Fold, Front, Layout, Loop, Plan, Point, Wall
from .plan import crossing, lerp
from .plan import nearest_wall, segment_position
from .sections import carried

PARALLEL = 1e-3  # Sine of the angle below which walls count as one straight line.
FLAT = 0.2  # Below this, a wall can't slide along its neighbour without running far off.


@dataclass
class Edit:
    """A changed plan, before its walls are joined up again.

    ``ends`` has the new ends of every old wall. ``extra`` walls close the gaps.
    """

    plan: Plan
    ends: list[tuple[Point, Point]]
    extra: list[tuple[Point, Point, Wall]]
    moved: frozenset[int] = frozenset()  # Walls that moved sideways as a whole.
    curves: dict[int, float] | None = None  # New radii, if those change.

    def result(self) -> Plan:
        plan = Plan()
        for wall, (a, b) in zip(self.plan.walls, self.ends):
            plan.add_wall(a, b, wall.height, wall.thickness, wall.slope)
        for a, b, wall in self.extra:
            plan.add_wall(a, b, wall.height, wall.thickness, wall.slope)
        plan.apart = [Apart(room.spot) for room in self.plan.apart]
        plan.fronts = [self._carry_front(front) for front in self.plan.fronts]
        plan.sections = [carried(s, self.plan, self.ends, self.moved) for s in self.plan.sections]
        radii = {}
        for point, radius in (self.plan.curves if self.curves is None else self.curves).items():
            for wall, ends in zip(self.plan.walls, self.ends):
                if point in (wall.a, wall.b):
                    radii[ends[0 if wall.a == point else 1]] = radius
        plan.curve_at(radii)
        for wall, ends in zip(self.plan.walls, self.ends):
            for group in range(len(plan.apart) + 1):
                tops = self.plan.tops_of(group)
                plan.top_at({end: tops[i] for i, end in zip((wall.a, wall.b), ends) if i in tops},
                            group)
        plan.folds = [self._follow(fold) for fold in self.plan.folds]
        plan.curve_steps = self.plan.curve_steps
        return plan

    def _carry_front(self, front: Front) -> Front:
        """A gable still on its wall, as far from the end that stayed as before."""
        for index, (wall, new) in enumerate(zip(self.plan.walls, self.ends)):
            old = self.plan.ends(wall)
            along, away = segment_position(front.spot, *old)
            if away > MERGE_DISTANCE or not 0 <= along <= math.dist(*old):
                continue
            if old == new or math.dist(*new) < 1e-6:
                return front
            before, after = _direction(*old), _direction(*new)
            if index in self.moved:
                n = _normal(before)
                shift = _dot(_minus(new[0], old[0]), n)
                spot = (front.spot[0] + n[0] * shift, front.spot[1] + n[1] * shift)
            else:
                end = 0 if old[0] == new[0] else 1
                along = _dot(_minus(front.spot, old[end]), before)
                spot = (new[end][0] + after[0] * along, new[end][1] + after[1] * along)
            n = _normal(after)
            inward = n if _dot(front.inward, _normal(before)) > 0 else (-n[0], -n[1])
            return replace(front, spot=spot, inward=inward)
        return front

    def _follow(self, fold: Fold) -> Fold:
        """A cut in the roof with the ends that were at a corner still there."""
        points = list(fold.points)
        for k in (0, -1):
            for wall, ends in zip(self.plan.walls, self.ends):
                for i, end in zip((wall.a, wall.b), ends):
                    if math.dist(self.plan.points[i], points[k][:2]) < MERGE_DISTANCE:
                        points[k] = (*end, points[k][2])
                        break
        if points == list(fold.points) or math.dist(points[0][:2], points[-1][:2]) < 0.05:
            return fold
        first, last = points[0][:2], points[-1][:2]
        old = fold.points[0][:2], fold.points[-1][:2]
        between = [(*lerp(first, last, math.dist(old[0], p[:2]) / math.dist(*old)), p[2])
                   for p in points[1:-1]]
        return Fold((points[0], *between, points[-1]), fold.loose)

    def carry(self, openings: list[Opening], walls: list[int | None]) -> list[Opening]:
        """The doors and windows in their new places. ``walls`` says where each one was."""
        result = []
        for opening, index in zip(openings, walls):
            if index is None:
                result.append(opening)
                continue
            old, new = self.plan.ends(self.plan.walls[index]), self.ends[index]
            if old == new or math.dist(*new) < 1e-6:
                result.append(opening)
                continue
            before, after = _direction(*old), _direction(*new)
            if index in self.moved:
                shift = _dot(_minus(new[0], old[0]), _normal(before))
                n = _normal(before)
                point = (opening.point[0] + n[0] * shift, opening.point[1] + n[1] * shift)
            else:  # Measured from the end that stayed.
                end = 0 if old[0] == new[0] else 1
                along = _dot(_minus(opening.point, old[end]), before)
                point = (new[end][0] + after[0] * along, new[end][1] + after[1] * along)
            left = _dot(opening.front, _normal(before)) > 0
            n = _normal(after)
            result.append(replace(opening, point=point, front=n if left else (-n[0], -n[1])))
        return result


def _minus(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _direction(a: Point, b: Point) -> Point:
    length = math.dist(a, b)
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def _normal(d: Point) -> Point:
    """A quarter turn to the left."""
    return (-d[1], d[0])


def normal_of(plan: Plan, index: int) -> Point:
    return _normal(_direction(*plan.ends(plan.walls[index])))


def _sine(plan: Plan, first: int, second: int) -> float:
    a, b = (_direction(*plan.ends(plan.walls[i])) for i in (first, second))
    return a[0] * b[1] - a[1] * b[0]


def _at(plan: Plan, point: int) -> list[int]:
    return [i for i, w in enumerate(plan.walls) if point in (w.a, w.b)]


def straight_run(plan: Plan, index: int) -> set[int]:
    """The walls that make one straight line with this one."""
    run, new = {index}, [index]
    while new:
        wall = plan.walls[new.pop()]
        for point in (wall.a, wall.b):
            for other in _at(plan, point):
                if other not in run and abs(_sine(plan, index, other)) < PARALLEL:
                    run.add(other)
                    new.append(other)
    return run


def move_wall(plan: Plan, index: int, offset: float, alone: bool = False) -> Edit:
    """Move a wall sideways, to its left. The walls connected to it stretch along.

    Walls in line with it come too. With ``alone`` they stay, and short walls fill the gap.
    """
    run = {index} if alone else straight_run(plan, index)
    n = normal_of(plan, index)
    d = (n[1], -n[0])
    ends = [plan.ends(w) for w in plan.walls]
    extra = []

    def set_end(i, point, place):
        a, b = ends[i]
        ends[i] = (place, b) if plan.walls[i].a == point else (a, place)

    for point in {p for i in run for p in (plan.walls[i].a, plan.walls[i].b)}:
        old = plan.points[point]
        place = (old[0] + n[0] * offset, old[1] + n[1] * offset)
        others = [i for i in _at(plan, point) if i not in run]
        if any(abs(_sine(plan, index, i)) < PARALLEL for i in others):
            extra.append((old, place, plan.walls[index]))
        else:
            if others and all(abs(_sine(plan, others[0], i)) < PARALLEL for i in others):
                if abs(_sine(plan, index, others[0])) > FLAT:  # Slide along it.
                    along = _direction(*plan.ends(plan.walls[others[0]]))
                    hit = crossing(place, (place[0] + d[0], place[1] + d[1]),
                                   old, (old[0] + along[0], old[1] + along[1]))
                    place = (place[0] + d[0] * hit[0], place[1] + d[1] * hit[0])
            for i in others:
                set_end(i, point, _tidy(place))
        for i in run:
            if point in (plan.walls[i].a, plan.walls[i].b):
                set_end(i, point, _tidy(place))
    extra = [(a, _tidy(b), w) for a, b, w in extra]
    return Edit(plan, ends, extra if offset else [], frozenset(run))


def move_point(plan: Plan, point: int, place: Point) -> Edit:
    """Move a corner with all the walls that meet there."""
    ends = [
        tuple(_tidy(place) if i == point else plan.points[i] for i in (w.a, w.b))
        for w in plan.walls
    ]
    return Edit(plan, ends, [])


def round_corner(plan: Plan, point: int, radius: float) -> Edit:
    """Turn a corner into a curve, or back into a corner if the radius is too small."""
    curves = {i: r for i, r in plan.curves.items() if i != point}
    if radius >= plan.smallest_radius(point):
        curves[point] = radius
    return Edit(plan, [plan.ends(w) for w in plan.walls], [], curves=curves)


def radius_at(plan: Plan, point: int, cursor: Point) -> float:
    """The radius of a curve at this corner whose middle is level with the cursor."""
    first, second, turn = plan.bend(point)
    corner = plan.points[point]
    x = y = 0.0
    for w in (plan.walls[first], plan.walls[second]):
        d = _direction(corner, plan.points[w.a + w.b - point])
        x, y = x + d[0], y + d[1]
    length = math.hypot(x, y)
    inwards = ((cursor[0] - corner[0]) * x + (cursor[1] - corner[1]) * y) / length
    return max(inwards, 0.0) / (1 / math.cos(turn / 2) - 1)


def largest_radius(plan: Plan, point: int) -> float:
    """What fits, with the other curves as they are."""
    first, second, turn = plan.bend(point)
    curves = plan.fitting_curves()
    room = []
    for i in (first, second):
        w = plan.walls[i]
        other = w.a + w.b - point
        used = curves[other] * math.tan(plan.bend(other)[2] / 2) if other in curves else 0.0
        room.append(plan.room_for_curves(i, {*curves, point}) - used)
    return max(min(room), 0.0) / math.tan(turn / 2)


def _tidy(p: Point) -> Point:
    return (round(p[0], 6), round(p[1], 6))


# Snapping


def snap_offset(plan: Plan, index: int, offset: float, reach: float, grid: float) -> float:
    """How far to move a wall: to line up with another corner, or in steps of the grid."""
    n = normal_of(plan, index)
    start = plan.points[plan.walls[index].a]
    own = {p for i in straight_run(plan, index) for p in (plan.walls[i].a, plan.walls[i].b)}
    level = [
        _dot(_minus(p, start), n) for i, p in enumerate(plan.points) if i not in own
    ]
    near = [v for v in level if abs(v - offset) < reach]
    if near:
        return min(near, key=lambda v: abs(v - offset))
    return round(offset / grid) * grid if grid > 0 else offset


def snap_corner(plan: Plan, point: int, cursor: Point, reach: float, grid: float) -> Point:
    """Where to put a corner: on another one, on a wall, in line with others or on the grid."""
    others = [p for i, p in enumerate(plan.points) if i != point]
    near = [p for p in others if math.dist(p, cursor) < reach]
    if near:
        return min(near, key=lambda p: math.dist(p, cursor))
    rest = Plan(plan.points, [w for w in plan.walls if point not in (w.a, w.b)])
    result = []
    for axis in (0, 1):
        level = [p[axis] for p in others if abs(p[axis] - cursor[axis]) < reach]
        if level:
            result.append(min(level, key=lambda v: abs(v - cursor[axis])))
        else:
            result.append(round(cursor[axis] / grid) * grid if grid > 0 else cursor[axis])
    index = nearest_wall(rest, cursor, reach)
    if index is not None:
        a, b = rest.ends(rest.walls[index])
        along = segment_position(tuple(result), a, b)[0]
        return lerp(a, b, min(max(along / math.dist(a, b), 0.0), 1.0))
    return tuple(result)


def snap_split(plan: Plan, index: int, along: float, reach: float, grid: float) -> Point | None:
    """Where a new corner goes on a wall, or None if the wall is too short for one."""
    wall = plan.walls[index]
    length = plan.length(wall)
    space = max(wall.thickness, 0.05)
    if length < 2 * space:
        return None
    guide = nearest(0.0, length, along, reach)
    if guide is not None:
        along = guide
    elif grid > 0:
        along = round(along / grid) * grid
    along = min(max(along, space), length - space)
    return lerp(*plan.ends(wall), along / length)


def walls_of_room(layout: Layout, room: Loop) -> set[int]:
    """The walls that go away with a room: all but those that another room needs."""
    rooms = {id(r) for r in layout.rooms if r is not room}
    gone = {i for i, side in room.sides if id(layout.loop_of[(i, 1 - side)]) not in rooms}
    for loop in layout.outsides:  # Walls that stand loose in the room.
        alone = all(r.component != loop.component for r in layout.rooms)
        if alone and layout.enclosing_room(loop) is room:
            gone |= {i for i, _ in loop.sides}
    return {i for i in gone if i < layout.straight}
