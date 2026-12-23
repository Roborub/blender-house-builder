"""Works out where the wall tool puts the next point. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .guides import Span, nearest, wall_span
from .plan import Plan, Point, crossing, lerp, nearest_wall, segment_position

ANGLE_STEP = math.radians(45)


@dataclass(frozen=True)
class Snap:
    point: Point
    kind: str = ""  # POINT, WALL, BELOW, or empty.
    guide: Point | None = None  # A point this one lines up with.
    span: Span | None = None  # A wall whose halves, thirds and quarters matter here.


def _round(value: float, step: float) -> float:
    return round(value / step) * step if step > 0 else value


def snap(plan: Plan, cursor: Point, start: Point | None, reach: float, grid: float,
         angles: bool, below: Plan = Plan(), guides: bool = True) -> Snap:
    """The best point near ``cursor``: a wall's end, a wall, or the grid.

    ``reach`` is how close to a wall counts as on it. With ``start`` and ``angles``,
    the new wall keeps to steps of 45 degrees. ``below`` has the walls of the storey below.
    Without ``guides`` it doesn't line up with corners, nor with the halves, thirds and
    quarters of walls.
    """
    others = [p for p in plan.points if p != start]
    if others:
        corner = min(others, key=lambda p: math.dist(p, cursor))
        if math.dist(corner, cursor) < reach:
            return Snap(corner, "POINT")

    if start is None or not angles or math.dist(start, cursor) < 1e-6:
        found = _on_wall(plan, cursor, reach, grid, guides)
        if found is None and below.points:
            corner = min(below.points, key=lambda p: math.dist(p, cursor))
            found = corner if math.dist(corner, cursor) < reach else None
            if found:
                return Snap(found, "BELOW")
            found = _on_wall(below, cursor, reach, grid, guides)
            found = found and replace(found, kind="BELOW")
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
    def ahead(p):
        return (p[0] - start[0]) * d[0] + (p[1] - start[1]) * d[1]

    level = []
    for p in [*others, *below.points] if guides else ():
        t = ahead(p)
        if t > 0.01 and abs(t - along) < reach:
            level.append((abs(t - along), t, p))
    if guides and not level:  # Or with a part of a wall that runs the same way.
        for source in (plan, below):
            for i, w in enumerate(source.walls):
                span = wall_span(source, i)
                low, high = sorted((ahead(span.a), ahead(span.b)))
                if high - low < span.length * 0.999:
                    continue
                t = nearest(low, high, along, reach)
                if t is not None and t > 0.01:
                    p = min((p for p, _ in span.marks()), key=lambda p: abs(ahead(p) - t))
                    level.append((abs(t - along), t, p, span))
        if level:
            _, t, p, span = min(level, key=lambda found: found[0])
            return Snap(at(t), guide=p, span=span)
    if level:
        _, t, p = min(level)
        return Snap(at(t), guide=p)
    return Snap(at(_round(along, grid)))


def _on_wall(plan: Plan, cursor: Point, reach: float, grid: float,
             guides: bool) -> Snap | None:
    best = nearest_wall(plan, cursor, reach)
    if best is None:
        return None
    a, b = plan.ends(plan.walls[best])
    length = math.dist(a, b)
    along = segment_position(cursor, a, b)[0]
    guide = nearest(0.0, length, along, reach) if guides else None
    along = _round(along, grid) if guide is None else guide
    return Snap(lerp(a, b, min(max(along / length, 0.0), 1.0)), "WALL",
                span=wall_span(plan, best) if guides else None)


def snap_outline(plan: Plan, anchor: Point, outline: list[Point], reach: float,
                 push: float = 1.0) -> Point:
    """How far to move something so that it stands against the walls close to it.

    ``anchor`` is the point under the mouse. What reaches through a wall that the anchor is
    in front of is pushed back, by at most ``push``.
    """
    faces = []
    for w in plan.walls:
        a, b = plan.ends(w)
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        side = math.copysign(1.0, (anchor[1] - a[1]) * d[0] - (anchor[0] - a[0]) * d[1])
        faces.append((a, d, (-d[1] * side, d[0] * side), length, w.thickness / 2))
    moved = (0.0, 0.0)
    used = None
    for _ in range(2):  # Once for each direction, so it also fits into corners.
        best = None
        for a, d, n, length, half in faces:
            if used and abs(used[0] * n[1] - used[1] * n[0]) < 0.5:
                continue
            for p, q in zip(outline, outline[1:] + outline[:1]):
                size = math.dist(p, q)
                e = ((q[0] - p[0]) / size, (q[1] - p[1]) / size)
                # Its edge has to face the wall: outlines run counter-clockwise.
                if e[1] * n[0] - e[0] * n[1] > -0.999:
                    continue
                along = [((r[0] + moved[0] - a[0]) * d[0] + (r[1] + moved[1] - a[1]) * d[1])
                         for r in (p, q)]
                if max(along) < 0.05 or min(along) > length - 0.05:
                    continue
                away = (p[0] + moved[0] - a[0]) * n[0] + (p[1] + moved[1] - a[1]) * n[1]
                gap = half - away
                if -reach < gap < push and (best is None or abs(gap) < abs(best[0])):
                    best = (gap, n)
        if best is None:
            break
        gap, used = best
        moved = (moved[0] + used[0] * gap, moved[1] + used[1] * gap)
    return moved
