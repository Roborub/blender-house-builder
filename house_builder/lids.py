"""Where a roof section that was shaped by hand comes down below the top of the walls. No ``bpy``.

The walls are made whole first. Then what is above such a roof is cut away, and the rooms get a
ceiling along its slope. A lid is a convex outline with the height of the roof's underside.
"""

from __future__ import annotations

import math

from .attic import below, highest, planes, without
from .eaves import RoofEdge
from .meshdata import MeshData, dot, face_normal
from .plan import Layout, Point, area, contains, crossing, lerp, segment_position
from .polygons import convex_pieces, simplify
from .regions import combine, pieces
from .sections import Space, cut_away
from .solids import DOWN

LEAST = 1e-3


def slope_of(level) -> tuple[Point, float]:
    """How a flat height changes along x and y, and what it is at the origin."""
    start = level((0.0, 0.0))
    return (level((1.0, 0.0)) - start, level((0.0, 1.0)) - start), start


def split(outline, level, height: float):
    """The parts of a convex outline where a slope is above a height and below it."""
    slope, start = slope_of(level)
    parts = (below(outline, (-slope[0], -slope[1]), start - height),
             below(outline, slope, height - start))
    return [part if len(part) > 2 and abs(area(part)) > LEAST / 10 else [] for part in parts]


def low_parts(slopes, height: float, taken=()) -> list:
    """The parts of slopes that are below a height, without the outlines that are ``taken``."""
    result = []
    for outline, level in slopes:
        for piece in convex_pieces(outline if area(outline) > 0 else outline[::-1]):
            part = split(piece, level, height - 1e-5)[1]
            if part:
                result += [(p, level) for p in (without(part, taken) if taken else [part])]
    return result


def find_lids(edges: list[RoofEdge]) -> list:
    """The lids of all roofs, except where another roof stands above them. What only hangs over
    doesn't count."""
    if not any(roof.solid is not None and roof.lids for roof in edges):
        return []
    walls = [roof.wall for roof in edges if roof.slopes and not (roof.gables and roof.shaped)
             or not roof.slopes and not roof.shaped]
    own = []
    for roof in edges:
        for outline, level in roof.lids if roof.solid is not None else ():
            own += [(part, level) for part in overlapping(outline, roof.wall)]
            own += [(part, level) for part in without(outline, walls)]  # On outside walls.
    others = [(roof.edge, lambda p, z=roof.low: z) for roof in edges
              if not roof.shaped and not roof.slopes]
    standing = []
    for roof in edges:
        if roof.gables and roof.shaped:
            continue
        slopes = [f for f in others if f[0] is roof.edge] or planes([roof])
        for outline, level in slopes:
            standing += [(part, level) for part in overlapping(outline, roof.wall)]
    wanted = {id(level) for _, level in own}
    return [lid for lid in highest([*own, *standing]) if id(lid[1]) in wanted]


def overlapping(one, other) -> list:
    """What two outlines share."""
    found = combine([[one], [other]], lambda u: None if None in u else True)
    return [part for shape in found.get(True, ()) for part in pieces(shape)]


def spaces_above(lids) -> list[tuple[Space, bool]]:
    """What is above the lids, to cut away of walls and all that is on them."""
    result = []
    for outline, level in lids:
        points = [(*p, level(p)) for p in outline]
        n = face_normal(points)
        n = tuple(-c for c in n) if n[2] > 0 else n
        sides = [(n, dot(n, points[0]), False)]
        for a, b in zip(outline, outline[1:] + outline[:1]):
            length = math.dist(a, b)
            if length < 1e-7:
                continue
            out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length, 0.0)
            beyond = tuple(c + o * 1e-3 for c, o in zip(lerp(a, b, 0.5), out))
            edge = not any(contains(other, beyond) for other, _ in lids)
            sides.append((out, dot(out, (*a, 0.0)), edge))
        result.append((Space(sides), True))
    return result


def lowered(mesh: MeshData, lids) -> MeshData:
    return cut_away(mesh, spaces_above(lids)) if lids and mesh.faces else mesh


def slant(mesh: MeshData, room: list[Point], height: float, lids, material: str, openings=()):
    """The ceiling of a room where a roof is lower than its flat one."""
    lids = low_parts(lids, height)
    found = combine([[room], [outline for outline, _ in lids], list(openings)],
                    lambda u: u[1] if u[0] is not None and u[2] is None else None)
    for number, shapes in found.items():
        island = mesh.new_island()
        for piece in (p for shape in shapes for p in pieces(shape)):
            piece = simplify(piece)
            if len(piece) > 2:
                mesh.face([(*p, lids[number][1](p)) for p in piece], DOWN, material, island)


def add_steps(mesh: MeshData, layout: Layout, houses, height: float, lids, outer: str,
              plaster: str) -> None:
    """Upright walls between a lid and the higher part of the house beside it, for example below
    another section. Where a wall of the house is, that one gets its outside back."""
    lids = low_parts(lids, height)
    solid = [(*layout.plan.ends(w), w.thickness / 2) for w in layout.plan.walls]
    found = combine([[outline for outline, _ in lids]], lambda u: u[0])
    for number, shapes in found.items():
        level = lids[number][1]
        for loop in (part for shape in shapes for part in (shape, *shape.holes)):
            for i, beside in enumerate(loop.beside):
                a, b = loop.points[i], loop.points[(i + 1) % len(loop.points)]
                length = math.dist(a, b)
                if length < 1e-3:
                    continue
                out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
                beyond = tuple(c + o * 5e-3 for c, o in zip(lerp(a, b, 0.5), out))
                if not any(contains(house, beyond) for house in houses):
                    continue
                tops = [height, height]
                if beside and beside[0] is not None:
                    tops = [min(height, lids[beside[0]][1](p)) for p in (a, b)]
                lows = [level(p) for p in (a, b)]
                gaps = [t - z for t, z in zip(tops, lows)]
                if max(gaps) < LEAST or min(gaps) < -LEAST:
                    continue  # The step is the other one's.
                points = [(*a, lows[0]), (*b, lows[1]), (*b, tops[1]), (*a, tops[0])]
                points = [p for k, p in enumerate(points) if math.dist(p, points[k - 1]) > 1e-4]
                if len(points) < 3:
                    continue
                mesh.face(points, (-out[0], -out[1], 0.0), outer)
                if not any(segment_position(beyond, p, q)[1] < half + 1e-3
                           and -half < segment_position(beyond, p, q)[0] < math.dist(p, q) + half
                           for p, q, half in solid):
                    mesh.face(points, (*out, 0.0), plaster)


def top_of(layout: Layout, wall: int, shift: float = 0.0) -> list[tuple[float, float]]:
    """How high a wall still is below the lids: metres along it and height wherever that changes.

    Nothing if no lid is above it. ``shift`` is to the left of its middle.
    """
    height = layout.plan.walls[wall].height
    d = layout.direction((wall, 0))
    a, b = ((p[0] - d[1] * shift, p[1] + d[0] * shift)
            for p in layout.plan.ends(layout.plan.walls[wall]))
    length = math.dist(a, b)
    lids = low_parts(layout.lids, height)
    stops = {0.0, 1.0}
    for outline, _ in lids:
        for p, q in zip(outline, outline[1:] + outline[:1]):
            hit = crossing(a, b, p, q)
            if hit and 0 < hit[0] < 1 and -1e-6 <= hit[1] <= 1 + 1e-6:
                stops.add(hit[0])
    stops, result, found = sorted(stops), [], False
    for s, t in zip(stops, stops[1:]):
        if (t - s) * length < 1e-4:
            continue
        middle = lerp(a, b, (s + t) / 2)
        level = next((level for outline, level in lids if contains(outline, middle)), None)
        found = found or level is not None
        result += [(u * length, height if level is None else min(height, level(lerp(a, b, u))))
                   for u in (s, t)]
    return result if found else []

