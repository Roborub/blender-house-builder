"""Narrow metal roofs along the foot of the gables in front of a roof. No ``bpy``."""

from __future__ import annotations

import math

from .exterior_params import ExteriorParams
from .materials import STRIP
from .meshdata import MeshData
from .openings import Placed
from .plan import MERGE_DISTANCE, Layout, segment_position
from .shape import sheets_of
from .solids import slab

SLOPE = 0.5  # Down per metre out.
EDGE = 0.05  # Height of its front.
ABOVE = 0.06  # How far its top is above the foot of the gable.
GAP = 0.04
SHORTEST = 0.3
SEAMS = 0.45  # The most that they are apart.
SEAM = (0.025, 0.025)  # Width and height.


def add_strips(mesh: MeshData, layout: Layout, placed: list[Placed], params: ExteriorParams,
               thickness: float, sections=()) -> None:
    """``thickness`` is that of the roof over the gables, which the strips stay below.
    ``sections`` has the gables of roof sections."""
    if not params.gable_strips:
        return
    deep = params.strip_depth
    for fronts in ([s.fronts.values() for s in sheets_of(layout.source)], sections):
        for fitted in (f for some in fronts for f in some):
            a, b = fitted.feet
            width = fitted.width
            d = ((b[0] - a[0]) / width, (b[1] - a[1]) / width)
            walls = [i for i, w in enumerate(layout.plan.walls)
                     if all(segment_position(p, a, b)[1] < MERGE_DISTANCE
                            for p in layout.plan.ends(w))]
            if not walls:
                continue
            face = max(layout.plan.walls[i].thickness for i in walls) / 2
            top = fitted.base + ABOVE
            low = top - deep * SLOPE - EDGE
            steep = math.tan(math.radians(fitted.pitch))
            aside = (ABOVE + GAP) / steep + thickness * math.hypot(1, 1 / steep)
            for u0, u1 in _free(layout, placed, walls, (a, d), (aside, width - aside), low, top):
                _strip(mesh, a, d, (u0, u1), face, deep, top)


def _free(layout, placed, walls, line, ends, low, top):
    """The parts of a stretch of wall without doors and windows at these heights."""
    (a, d), spans = line, [ends]
    for p in placed:
        if not p or p.problem or p.wall not in walls:
            continue
        side, below, above = p.cover()
        if p.z0 - below - GAP > top or p.z1 + above + GAP < low:
            continue
        q = p.point(layout.plan)
        u = (q[0] - a[0]) * d[0] + (q[1] - a[1]) * d[1]
        reach = p.params.width / 2 + side + GAP
        spans = [part for u0, u1 in spans
                 for part in ((u0, min(u1, u - reach)), (max(u0, u + reach), u1))]
    return [(u0, u1) for u0, u1 in spans if u1 - u0 > SHORTEST]


def _strip(mesh: MeshData, a, d, ends, face: float, deep: float, top: float) -> None:
    """One piece, with seams that stand up from it."""
    out = (d[1], -d[0])
    length = ends[1] - ends[0]

    def at(u):
        return (a[0] + d[0] * u + out[0] * face, a[1] + d[1] * u + out[1] * face)

    edge = top - deep * SLOPE
    slab(mesh, [(0.0, edge - EDGE), (deep, edge - EDGE), (deep, edge), (0.0, top)],
         at(sum(ends) / 2), out, length, STRIP)
    count = max(1, math.ceil(length / SEAMS))
    wide, high = SEAM
    for k in range(count + 1):
        u = ends[0] + wide / 2 + (length - wide) * k / count
        slab(mesh, [(0.0, top - 0.005), (deep, edge - 0.005), (deep, edge + high),
                    (0.0, top + high)], at(u), out, wide, STRIP)
