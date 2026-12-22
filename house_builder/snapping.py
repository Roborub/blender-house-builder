"""Works out where the wall tool puts the next point. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .plan import Plan, Point, crossing, lerp, nearest_wall, segment_position

ANGLE_STEP = math.radians(45)


@dataclass(frozen=True)
class Snap:
    point: Point
    kind: str = ""  # POINT, WALL, BELOW, or empty.
    guide: Point | None = None  # A point this one lines up with.


def _round(value: float, step: float) -> float:
    return round(value / step) * step if step > 0 else value


def snap(plan: Plan, cursor: Point, start: Point | None, reach: float, grid: float,
         angles: bool, below: Plan = Plan()) -> Snap:
    """The best point near ``cursor``: a wall's end, a wall, or the grid.

    ``reach`` is how close to a wall counts as on it. With ``start`` and ``angles``,
    the new wall keeps to steps of 45 degrees. ``below`` has the walls of the storey below.
    """
    others = [p for p in plan.points if p != start]
    if others:
        nearest = min(others, key=lambda p: math.dist(p, cursor))
        if math.dist(nearest, cursor) < reach:
            return Snap(nearest, "POINT")

    if start is None or not angles or math.dist(start, cursor) < 1e-6:
        found = _on_wall(plan, cursor, reach, grid)
        if found is None and below.points:
            corner = min(below.points, key=lambda p: math.dist(p, cursor))
            found = corner if math.dist(corner, cursor) < reach else None
            found = found or getattr(_on_wall(below, cursor, reach, grid), "point", None)
            found = found and Snap(found, "BELOW")
        return found or Snap((_round(cursor[0], grid), _round(cursor[1], grid)))

    angle = math.atan2(cursor[1] - start[1], cursor[0] - start[0])
    angle = _round(angle, ANGLE_STEP)
    d = (math.cos(angle), math.sin(angle))
    along = (cursor[0] - start[0]) * d[0] + (cursor[1] - start[1]) * d[1]

    def at(distance):
        # Rounded, so a wall along the grid is exactly straight.
        return (round(start[0] + d[0] * distance, 6), round(start[1] + d[1] * distance, 6))

    hits = []
    for w in plan.walls:
        a, b = plan.ends(w)
        hit = crossing(start, (start[0] + d[0], start[1] + d[1]), a, b)
        if hit and hit[0] > 0.01 and 0 <= hit[1] <= 1 and abs(hit[0] - along) < reach:
            hits.append((abs(hit[0] - along), hit[0]))
    if hits:
        return Snap(at(min(hits)[1]), "WALL")
    # Line up with another point, so a room closes square whatever its lengths are.
    level = []
    for p in [*others, *below.points]:
        t = (p[0] - start[0]) * d[0] + (p[1] - start[1]) * d[1]
        if t > 0.01 and abs(t - along) < reach:
            level.append((abs(t - along), t, p))
    if level:
        _, t, p = min(level)
        return Snap(at(t), guide=p)
    return Snap(at(_round(along, grid)))


def _on_wall(plan: Plan, cursor: Point, reach: float, grid: float) -> Snap | None:
    best = nearest_wall(plan, cursor, reach)
    if best is None:
        return None
    a, b = plan.ends(plan.walls[best])
    length = math.dist(a, b)
    along = _round(segment_position(cursor, a, b)[0], grid)
    return Snap(lerp(a, b, min(max(along / length, 0.0), 1.0)), "WALL")
