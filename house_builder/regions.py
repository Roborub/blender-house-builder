"""Overlaps floor plans of rooms and storeys, to find what covers what. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

from .plan import Point, area, contains, crossing, segment_position
from .polygons import convex_pieces

WELD = 1e-3
STEP_ANGLE = 0.05  # Edges that turn less than this count as one straight line.


@dataclass
class Shape:
    """A counter-clockwise outline with the holes in it.

    ``beside[i]`` is what lies across the edge from point i to the next one.
    """

    points: list[Point]
    beside: list
    holes: list["Shape"] = field(default_factory=list)


def combine(layers, choose) -> dict:
    """Overlap layers of polygons and collect the areas that belong together.

    ``choose`` gets a tuple with the polygon's number in each layer, or None outside of
    all of them. Areas for which it returns the same key are joined. With None, they are
    left out. Returns the shapes for each key.
    """
    nodes, edges = _arrange(tuple(tuple(map(tuple, p)) for layer in layers for p in layer))

    boxes = [[(*map(min, zip(*polygon)), *map(max, zip(*polygon))) for polygon in layer]
             for layer in layers]

    def under(p):
        x, y = p
        found = []
        for layer, sizes in zip(layers, boxes):
            for i, (x0, y0, x1, y1) in enumerate(sizes):
                if x0 <= x <= x1 and y0 <= y <= y1 and contains(layer[i], p):
                    found.append(i)
                    break
            else:
                found.append(None)
        return tuple(found)

    borders: dict = {}
    for a, b in edges:
        p, q = nodes[a], nodes[b]
        length = math.dist(p, q)
        n = (-(q[1] - p[1]) / length * WELD / 2, (q[0] - p[0]) / length * WELD / 2)
        middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        left = under((middle[0] + n[0], middle[1] + n[1]))
        right = under((middle[0] - n[0], middle[1] - n[1]))
        k, m = choose(left), choose(right)
        if k == m:
            continue
        if k is not None:
            borders.setdefault(k, {}).setdefault(a, []).append((b, right))
        if m is not None:
            borders.setdefault(m, {}).setdefault(b, []).append((a, left))
    return {key: _shapes(nodes, border) for key, border in borders.items()}


@lru_cache(4096)  # Most of a house stays the same from one update to the next.
def _arrange(polygons):
    """All corners, and all edges cut where they meet others."""
    nodes: list[Point] = []

    def node(p):
        for i, q in enumerate(nodes):
            if abs(p[0] - q[0]) < WELD and abs(p[1] - q[1]) < WELD:
                return i
        nodes.append((p[0], p[1]))
        return len(nodes) - 1

    lines = set()
    for polygon in polygons:
        numbers = [node(p) for p in polygon]
        for a, b in zip(numbers, numbers[1:] + numbers[:1]):
            if a != b:
                lines.add((min(a, b), max(a, b)))
    ordered = sorted(lines)
    boxes = [(min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
             for p, q in ((nodes[a], nodes[b]) for a, b in ordered)]
    for i, (a, b) in enumerate(ordered):
        x0, y0, x1, y1 = boxes[i]
        for (c, d), box in zip(ordered[i + 1:], boxes[i + 1:]):
            if box[0] > x1 or box[2] < x0 or box[1] > y1 or box[3] < y0:
                continue
            if len({a, b, c, d}) == 4:
                hit = crossing(nodes[a], nodes[b], nodes[c], nodes[d])
                if hit and 0 < hit[0] < 1 and 0 < hit[1] < 1:
                    p, q = nodes[a], nodes[b]
                    node((p[0] + (q[0] - p[0]) * hit[0], p[1] + (q[1] - p[1]) * hit[0]))
    edges = set()
    for a, b in ordered:
        on = []
        x0, x1 = sorted((nodes[a][0], nodes[b][0]))
        y0, y1 = sorted((nodes[a][1], nodes[b][1]))
        for i, p in enumerate(nodes):
            if not (x0 - WELD < p[0] < x1 + WELD and y0 - WELD < p[1] < y1 + WELD):
                continue
            along, away = segment_position(p, nodes[a], nodes[b])
            if i in (a, b) or (away < WELD and 0 < along < math.dist(nodes[a], nodes[b])):
                on.append((math.dist(nodes[a], p), i))
        numbers = [i for _, i in sorted(on)]
        edges.update((min(p, q), max(p, q)) for p, q in zip(numbers, numbers[1:]))
    return nodes, sorted(edges)


def _shapes(nodes, border) -> list[Shape]:
    loops = []
    while border:
        start = next(iter(border))
        a, before, points, beside = start, None, [], []
        while a in border:
            options = border[a]
            if before is not None and len(options) > 1:  # Areas that touch stay apart.
                back = math.atan2(nodes[before][1] - nodes[a][1], nodes[before][0] - nodes[a][0])
                options.sort(key=lambda o: (back - math.atan2(
                    nodes[o[0]][1] - nodes[a][1], nodes[o[0]][0] - nodes[a][0])) % math.tau)
            b, other = options.pop(0)
            if not options:
                del border[a]
            points.append(nodes[a])
            beside.append(other)
            before, a = a, b
            if a == start:
                break
        loops.append(_straighten(points, beside))
    outer = [Shape(p, b) for p, b in loops if area(p) > WELD**2]
    for p, b in loops:
        if area(p) < -WELD**2:
            around = [s for s in outer if contains(s.points, _inner_point(p))]
            if around:
                min(around, key=lambda s: area(s.points)).holes.append(Shape(p, b))
    return outer


def _inner_point(points):
    """A point just inside a clockwise outline."""
    a, b = points[0], points[1]
    length = math.dist(a, b)
    n = ((b[1] - a[1]) / length * WELD / 2, -(b[0] - a[0]) / length * WELD / 2)
    return ((a[0] + b[0]) / 2 + n[0], (a[1] + b[1]) / 2 + n[1])


def _straighten(points, beside):
    """Join edges in one line that have the same thing across them."""
    i = 0
    while len(points) > 3 and i < len(points):
        a, p, b = points[i - 1], points[i], points[(i + 1) % len(points)]
        if beside[i - 1] == beside[i] and segment_position(p, a, b)[1] < 1e-5:
            points.pop(i)
            beside.pop(i)
            i = 0
        else:
            i += 1
    return points, beside


def spread(points: list[Point], *reaches: list[float]):
    """Move every edge of an outline outwards by its own distance.

    Takes several lists of distances and returns an outline for each, with matching
    corners, and the edge that each corner starts. Where edges in one line move by
    different distances there is a step, which has no edge: None.
    """
    n = len(points)
    results: list[list[Point]] = [[] for _ in reaches]
    numbers = []
    for i in range(n):
        p = points[i]
        d0, d1 = (_direction(points[k], points[(k + 1) % n]) for k in ((i - 1) % n, i))
        out0, out1 = (d0[1], -d0[0]), (d1[1], -d1[0])
        turn = d0[0] * d1[1] - d0[1] * d1[0]
        level = all(abs(r[i - 1] - r[i]) < 1e-6 for r in reaches)
        step = abs(turn) < STEP_ANGLE and not level
        for result, reach in zip(results, reaches):
            r0, r1 = reach[i - 1], reach[i]
            if step:
                result.append((p[0] + out0[0] * r0, p[1] + out0[1] * r0))
                result.append((p[0] + out1[0] * r1, p[1] + out1[1] * r1))
            elif level:
                scale = r1 / max(0.02, 1 + d0[0] * d1[0] + d0[1] * d1[1])
                result.append((p[0] + (out0[0] + out1[0]) * scale,
                               p[1] + (out0[1] + out1[1]) * scale))
            else:
                a, b = (p[0] + out0[0] * r0, p[1] + out0[1] * r0), (
                    p[0] + out1[0] * r1, p[1] + out1[1] * r1)
                along = ((b[0] - a[0]) * d1[1] - (b[1] - a[1]) * d1[0]) / turn
                result.append((a[0] + d0[0] * along, a[1] + d0[1] * along))
        numbers += [None, i] if step else [i]
    return (*results, numbers)


def _direction(a: Point, b: Point) -> Point:
    length = math.dist(a, b)
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def joined(shape, hole):
    """The shape with a cut that connects it to the hole, so that one outline is enough."""
    pairs = sorted(
        (math.dist(p, q), i, j) for i, p in enumerate(shape.points)
        for j, q in enumerate(hole.points)
    )
    _, i, j = pairs[0]
    order = [*range(j, len(hole.points)), *range(j)]
    return Shape(
        [*shape.points[:i + 1], *(hole.points[k] for k in order), hole.points[j],
         *shape.points[i:]],
        [*shape.beside[:i], None, *(hole.beside[k] for k in order), None, *shape.beside[i:]],
        shape.holes,
    )


def pieces(shape: Shape) -> list:
    """A shape as outlines without holes."""
    if not shape.holes:
        return [shape.points]
    for hole in sorted(shape.holes, key=lambda h: -max(p[0] for p in h.points)):
        shape = joined(shape, hole)
    return convex_pieces(shape.points)
