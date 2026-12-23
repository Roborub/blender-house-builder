"""Guides at halves, thirds and quarters of a wall. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .plan import Layout, Plan, Point, lerp, segment_position

FRACTIONS = ((1 / 4, "1/4"), (1 / 3, "1/3"), (1 / 2, "1/2"), (2 / 3, "2/3"), (3 / 4, "3/4"))
TOUCHING = 1e-3
CROWDED = 30  # On a short wall, guides reach less far, so there is room between them.


@dataclass(frozen=True)
class Span:
    """The stretch of wall that is divided."""

    a: Point
    b: Point
    half: float  # Of the wall's thickness.
    height: float

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)

    def marks(self) -> list[tuple[Point, str]]:
        return [(lerp(self.a, self.b, f), text) for f, text in FRACTIONS]


def wall_span(plan: Plan, index: int) -> Span:
    """A wall from corner to corner."""
    wall = plan.walls[index]
    return Span(*plan.ends(wall), wall.thickness / 2, wall.height)


def face_length(layout: Layout, wall: int, side: int) -> tuple[float, float]:
    """The ends of what looks like one wall from a side, in metres from the wall's start.

    In a room that is from corner to corner. Outdoors it is the whole front of the house, also
    where walls join it on the inside.
    """
    a = layout.start((wall, 0))
    d = layout.direction((wall, 0))
    own = layout.plan.ends(layout.plan.walls[wall])
    faces = {}
    for i, other in enumerate(layout.plan.walls):
        if any(segment_position(p, *own)[1] > TOUCHING for p in layout.plan.ends(other)):
            continue  # Not in line with it.
        e = layout.direction((i, 0))
        here = side if d[0] * e[0] + d[1] * e[1] > 0 else 1 - side
        ends = ((layout.right[(i, 0)], layout.left[(i, 1)]) if here
                else (layout.left[(i, 0)], layout.right[(i, 1)]))
        faces[i] = sorted((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1] for p in ends)
    low, high = faces.pop(wall)
    for start, end in sorted(faces.values()):
        if abs(start - high) < TOUCHING:
            high = end
    for start, end in sorted(faces.values(), reverse=True):
        if abs(end - low) < TOUCHING:
            low = start
    return low, high


def face_span(layout: Layout, index: int, side: int) -> Span:
    a, d = layout.start((index, 0)), layout.direction((index, 0))
    ends = [(a[0] + d[0] * u, a[1] + d[1] * u) for u in face_length(layout, index, side)]
    wall = layout.plan.walls[index]
    return Span(*ends, wall.thickness / 2, wall.height)


def nearest(low: float, high: float, along: float, reach: float) -> float | None:
    """The guide between two ends that is close to ``along``."""
    reach = min(reach, (high - low) / CROWDED)
    found = [low + (high - low) * f for f, _ in FRACTIONS]
    found = [u for u in found if abs(u - along) < reach]
    return min(found, key=lambda u: abs(u - along)) if found else None
