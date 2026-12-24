"""Collision of what is above the rooms: ceilings, roofs, gables and dormers. No ``bpy``.

It comes from the faces that are seen, so that it has the same holes for stairs and dormers. Every
face becomes a thin closed plate behind it, and a player who jumps against it or lands on it stops.
"""

from __future__ import annotations

import math
from functools import lru_cache

from .foundation import add_turned
from .materials import CEILING, PLASTER, ROOF, TRIM, WALL, kind_of
from .meshdata import MeshData, _axes
from .openings import holes_on
from .plan import Layout, area
from .polygons import convex_pieces, simplify
from .solids import rectangle

THICK = 0.1
LEAST = 0.01  # Smaller faces only cost time.
WIDE = 0.8  # Narrower undersides of a roof are only its edge.


def cover_collision(parts: dict[str, MeshData], layout: Layout, placed=(), dormers=()
                    ) -> dict[str, list[MeshData]]:
    """Convex pieces, by the part they belong to. ``parts`` are those of build_parts, perhaps with
    the roofs of porches."""
    found = {"Ceiling": [], "Roof": [], "Dormers": []}
    for name, plates in found.items():
        mesh = parts.get(name)
        for i in range(len(mesh.faces) if mesh else 0):
            points, n, kind = mesh.points(i), mesh.normal(i), kind_of(mesh.materials[i])
            if name == "Ceiling":
                solid = kind in {CEILING, PLASTER}
            else:  # Narrow trim is left out, but not the ceiling of a porch.
                solid = (kind == ROOF and n[2] > 0.05 or kind == WALL
                         or kind == TRIM and n[2] < -0.9 and _width(points, n) > WIDE)
            if solid:
                plates += plate(points, n)
    for wall in range(len(layout.plan.walls)):  # Windows in gables are closed, like all others.
        height = layout.plan.walls[wall].height
        tall = [p for p in placed if p.wall == wall and not p.problem and p.z1 > height + 1e-3
                and p.params.kind == "WINDOW"]
        a, d = layout.start((wall, 0)), layout.direction((wall, 0))
        half = layout.plan.walls[wall].thickness / 2
        for hole in holes_on(layout.plan, tall, (wall, 0)) if tall else ():
            p, q = rectangle(a, d, hole.u0, hole.u1, half, half + THICK)[:2]
            low = max(height, hole.z0)
            found["Roof"] += plate([(*p, low), (*q, low), (*q, hole.z1), (*p, hole.z1)],
                                   (-d[1], d[0], 0.0), half * 2)
    for dormer in dormers:
        if dormer.problem or not dormer.windows:
            continue
        front = [(-dormer.half, 0.0, 0.0), (dormer.half, 0.0, 0.0),
                 *((x, 0.0, dormer.under(x, 0.0)) for x in dormer.across(dormer.half)[::-1])]
        for piece in plate(front, (0.0, -1.0, 0.0)):
            piece.move((0.0, 0.0, dormer.z))
            found["Dormers"].append(MeshData())
            add_turned(found["Dormers"][-1], piece, dormer.point, dormer.uphill)
    return {name: plates for name, plates in found.items() if plates}


def _flat(points, n):
    """Points on a plane as seen from its front, and the way back."""
    if abs(n[2]) > 0.999:
        u, v = (1.0, 0.0, 0.0), (0.0, math.copysign(1.0, n[2]), 0.0)
    else:
        u, v = _axes(n)
    o = points[0]
    flat = [tuple(sum((p[k] - o[k]) * axis[k] for k in range(3)) for axis in (u, v))
            for p in points]
    return flat, lambda p, depth: tuple(
        o[k] + p[0] * u[k] + p[1] * v[k] - n[k] * depth for k in range(3))


def _width(points, n) -> float:
    """About how wide a face is, across its longest direction."""
    around = sum(math.dist(p, q) for p, q in zip(points, points[1:] + points[:1]))
    return 2 * abs(area(_flat(points, n)[0])) / around * 1.25


def plate(points, n, thick: float = THICK) -> list[MeshData]:
    """Closed convex plates with their front on a face."""
    return [piece.copy() for piece in _plates(tuple(points), n, thick)]


@lru_cache(4096)  # Most of a roof stays as it was between two updates.
def _plates(points, n, thick: float) -> list[MeshData]:
    flat, at = _flat(points, n)
    flat = simplify(flat if area(flat) > 0 else flat[::-1])
    result = []
    for piece in convex_pieces(flat) if len(flat) > 2 else ():
        if abs(area(piece)) < LEAST:
            continue
        mesh = MeshData()
        front, back = ([at(p, depth) for p in piece] for depth in (0.0, thick))
        mesh.face(front, n, WALL)
        mesh.face(back, tuple(-c for c in n), WALL)
        for k in range(len(piece)):
            j = (k + 1) % len(piece)
            edge = tuple(b - a for a, b in zip(front[k], front[j]))
            out = (edge[1] * n[2] - edge[2] * n[1], edge[2] * n[0] - edge[0] * n[2],
                   edge[0] * n[1] - edge[1] * n[0])
            mesh.face([front[k], front[j], back[j], back[k]], out, WALL)
        result.append(mesh)
    return result
