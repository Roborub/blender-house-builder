"""What hangs under and along the edges of roofs, and vents in them. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .exterior_params import ExteriorParams
from .materials import METAL, ROOF, TRIM
from .meshdata import MeshData, face_normal
from .plan import Point
from .regions import spread
from .solids import slab, tube

GUTTER = ((0.0, -0.11), (0.075, -0.11), (0.13, 0.0), (0.112, 0.0), (0.066, -0.095), (0.0, -0.095))
CORNICE = ((0.0, -0.2), (0.025, -0.2), (0.025, -0.11), (0.04, -0.09), (0.075, -0.045), (0.09, 0.0))
SPOUT = 0.07


@dataclass
class RoofEdge:
    """The rim of one roof. ``edge`` and ``wall`` have matching corners."""

    wall: list[Point]  # The outside of the walls below.
    edge: list[Point]
    free: list[bool]  # Which pieces hang over the open air.
    gables: set[int]
    low: float  # Height of the underside.
    top: float  # Height of the edge's upper side.
    slopes: list  # Edge number and corners of each face, one metre up per metre in.
    slope: float
    material: str = ROOF
    rakes: dict[int, float] = field(default_factory=dict)  # How far it reaches over gables.
    pitches: list[float] = field(default_factory=list)  # In degrees. 90 is upright.
    failed: bool = False  # It is flat because its slopes don't meet.
    shaped: bool = False  # Shaped by hand. Its heights are in metres and have no common edge.
    section: bool = False  # Of a storey with drawn roof sections. Those can overlap.
    others: list = field(default_factory=list)  # What to cut away of it, see sections.py.
    solid: list | None = None  # What it takes away of others, if not all below its slopes.
    lids: list = field(default_factory=list)  # Where it comes below its walls, see lids.py.
    drop: float = 0.0  # How much lower its underside is at the edge than at the wall.

    def piece(self, i: int):
        """The start of one piece on the wall and on the edge, its direction and length."""
        j = (i + 1) % len(self.edge)
        a, b = self.wall[i], self.wall[j]
        length = math.dist(a, b)
        if length < 0.05:
            return None
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        out = (d[1], -d[0])
        depth = (self.edge[i][0] - a[0]) * out[0] + (self.edge[i][1] - a[1]) * out[1]
        return a, d, out, length, depth


def _places(length: float, spacing: float, margin: float) -> list[float]:
    margin = min(margin, length / 2)
    free = length - 2 * margin
    count = max(1, math.ceil(free / spacing - 1e-6))
    return [margin + free * k / count for k in range(count + 1)] if free > 1e-3 else [length / 2]


def add_eaves(mesh: MeshData, roof: RoofEdge, params: ExteriorParams) -> None:
    kind, z = params.eaves, roof.low
    for i, free in enumerate(roof.free):
        found = roof.piece(i) if free else None
        if kind == "BOXED" or not found:
            continue
        a, d, out, length, depth = found
        if kind == "RAFTERS" and i not in roof.gables and depth > 0.08:
            for u in _places(length, params.eaves_spacing, 0.06):
                end = z - roof.drop * (1 - 0.03 / depth)
                profile = [(0.0, z - 0.14), (depth - 0.03, end - 0.08), (depth - 0.03, end),
                           (0.0, z)]
                slab(mesh, profile, (a[0] + d[0] * u, a[1] + d[1] * u), out, 0.05, TRIM)
        elif kind == "BRACKETS" and depth > 0.08:
            reach, tall = min(depth - 0.03, 0.5), min(max(0.25, depth), 0.5)
            curve = [(reach * (1 - 0.85 * math.sin(math.pi / 2 * k / 6)),
                      z - tall * (0.2 + 0.8 * (1 - math.cos(math.pi / 2 * k / 6))))
                     for k in range(7)]
            shape = [(0.0, z), (0.0, z - tall), *curve[::-1], (reach, z)]
            shape = [(r, h - roof.drop * r / depth) for r, h in shape]
            for u in _places(length, params.eaves_spacing, 0.1):
                slab(mesh, shape,
                     (a[0] + d[0] * u, a[1] + d[1] * u), out, 0.07, TRIM)
        elif kind == "DENTILS" and length > 0.3:
            for u in _places(length, 0.16, 0.08):
                p = (a[0] + d[0] * u, a[1] + d[1] * u)
                slab(mesh, [(0.02, z - 0.185), (0.06, z - 0.185), (0.06, z - 0.12), (0.02, z - 0.12)],
                     p, out, 0.08, TRIM)
    if kind in {"CORNICE", "DENTILS"}:
        _along(mesh, roof.wall, [i for i, f in enumerate(roof.free) if f], CORNICE, z, TRIM)


def _along(mesh, outline, pieces, profile, z, material, closed=False):
    """Run a profile of (distance outwards, height) along some edges of an outline."""
    n = len(outline)
    clean = all(math.dist(outline[k - 1], outline[k]) > 1e-6 for k in range(n))
    if not clean or not pieces:
        return
    chosen = set(pieces)
    reach = [1.0 if i in chosen else 0.0 for i in range(n)]
    rings = {}
    for d in {d for d, _ in profile}:
        found = spread(outline, [r * d for r in reach])
        starts = {i: k for k, i in enumerate(found[-1]) if i is not None}
        rings[d] = (found[0], starts)

    def ends(d, i):
        ring, starts = rings[d]
        k = starts[i]
        return ring[k], ring[(k + 1) % len(ring)]

    pairs = list(zip(profile, profile[1:]))
    if closed:
        pairs.append((profile[-1], profile[0]))
    for i in pieces:
        a, b = outline[i], outline[(i + 1) % n]
        length = math.dist(a, b)
        out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
        for (d0, z0), (d1, z1) in pairs:
            p0, q0 = ends(d0, i)
            p1, q1 = ends(d1, i)
            normal = (z1 - z0, d0 - d1)
            if math.dist(p0, q0) < 1e-5 or math.dist(p1, q1) < 1e-5:
                continue
            mesh.face([(*p0, z + z0), (*q0, z + z0), (*q1, z + z1), (*p1, z + z1)],
                      (out[0] * normal[0], out[1] * normal[0], normal[1]), material)
        for other, end, sign in (((i - 1) % n, 0, -1), ((i + 1) % n, 1, 1)):
            if other not in chosen:
                points = [(*ends(d, i)[end], z + h) for d, h in profile]
                points = [p for k, p in enumerate(points) if math.dist(p, points[k - 1]) > 1e-6]
                if not closed and profile[-1][0] > 0:
                    points.append((*ends(0.0, i)[end], z + profile[-1][1]))
                along = ((b[0] - a[0]) * sign, (b[1] - a[1]) * sign, 0.0)
                mesh.face(points, along, material)


def add_gutters(mesh: MeshData, roof: RoofEdge, params: ExteriorParams, ground) -> None:
    """``ground`` tells where a downspout at a point ends, or None where it can't be."""
    if not params.gutters:
        return
    n = len(roof.edge)
    pieces = [i for i in range(n) if roof.free[i] and i not in roof.gables]
    _along(mesh, roof.edge, pieces, GUTTER, roof.top - 0.01, METAL, closed=True)
    if not params.downspouts or not pieces:
        return
    chosen = set(pieces)
    # At both ends of a gutter. One that goes all the way around gets every other corner.
    spots = [(i, False) for i in pieces if (i - 1) % n not in chosen]
    spots += [(i, True) for i in pieces if (i + 1) % n not in chosen]
    if not spots:
        corners = [i for i in pieces if _turn(roof.edge, i) > 0.5]
        spots = [(i, False) for i in corners[::2]]
    for i, at_end in spots:
        found = roof.piece(i)
        if not found or found[3] < 0.4:
            continue
        a, d, out, length, depth = found
        u = length - 0.2 if at_end else 0.2
        p = (a[0] + d[0] * u, a[1] + d[1] * u)
        low = ground((p[0] + out[0] * 0.12, p[1] + out[1] * 0.12))
        if low is None:
            continue
        top = roof.top - 0.1
        far, near = depth + 0.05, 0.02 + SPOUT / 2
        bend = min(top, roof.low) - 0.05
        path = [(far, top), (far, bend), (near, bend - max(0.05, (far - near) * 0.6)),
                (near, low + 0.18), (near + 0.12, low + 0.06)]
        if path[2][1] > path[3][1] + 0.1:
            tube(mesh, path, p, out, SPOUT, SPOUT, METAL)


def _turn(outline, i) -> float:
    a, b, c = outline[i - 1], outline[i], outline[(i + 1) % len(outline)]
    u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
    return math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])


# Vents


def add_ridge_vents(mesh: MeshData, roof: RoofEdge, params: ExteriorParams) -> None:
    if not params.ridge_vent or not roof.slope:
        return
    sides: dict = {}
    for i, corners in roof.slopes:
        if i in roof.gables:
            continue
        for p, q in zip(corners, corners[1:] + corners[:1]):
            if p[2] > 0.3 and abs(p[2] - q[2]) < 1e-4 and math.dist(p, q) > 0.8:
                ends = sorted((tuple(round(c, 3) for c in p), tuple(round(c, 3) for c in q)))
                sides.setdefault(tuple(ends), []).append(corners)
    for (p, q), faces in sides.items():
        if len(faces) != 2:
            continue
        length = math.dist(p[:2], q[:2])
        d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
        z = roof.top + p[2] * roof.slope
        half, thick = 0.16, 0.05
        across = (-d[1], d[0])
        start = (p[0] + d[0] * length / 2, p[1] + d[1] * length / 2)
        drops = [half * roof.slope] * 2
        if roof.shaped:
            drops = _falls(sides[p, q], start, across, half)
            if min(drops) < 0.02:
                continue  # Not a ridge, but a bend in the slope or a valley.
        left, right = drops
        profile = [(-half, z - left), (0.0, z), (half, z - right), (half, z - right + thick),
                   (0.0, z + thick), (-half, z - left + thick)]
        slab(mesh, profile, start, across, length - 0.3, roof.material)


def _falls(faces, start, across, half: float) -> list[float]:
    """How far the slopes on both sides of a line go down over a distance."""
    result = [0.0, 0.0]
    for corners in faces:
        middle = [sum(c) / len(corners) for c in zip(*corners)]
        side = sum((m - s) * a for m, s, a in zip(middle, start, across))
        n = face_normal(corners)
        fall = (n[0] * across[0] + n[1] * across[1]) / n[2] * math.copysign(half, side)
        result[side > 0] = fall
    return result


def add_gable_vents(mesh: MeshData, roof: RoofEdge, params: ExteriorParams, tall=()) -> None:
    """A framed vent with slats in the middle of every gable that is high enough.

    There is none in a gable with a window, which ``tall`` has.
    """
    if not params.gable_vent or not roof.slope:
        return
    for i, corners in roof.slopes:
        if i not in roof.gables or not roof.free[i]:
            continue
        a, b = roof.edge[i], roof.edge[(i + 1) % len(roof.edge)]
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        high = max(c[2] for c in corners)
        tops = [c for c in corners if c[2] > high - 1e-3]
        peak = [sum(c) / len(tops) for c in zip(*tops)]
        height = peak[2] * roof.slope
        level = all(c in tops or c[2] < 1e-3 for c in corners) and len(tops) > 1
        if height < 0.7 or level and roof.shaped or any(c.matches(a, (d[1], -d[0])) for c in tall):
            continue
        size = min(0.6, height * 0.36)
        u = (peak[0] - a[0]) * d[0] + (peak[1] - a[1]) * d[1]
        front = {"NONE": 0.0, "LOGS": 0.05}.get(params.siding, 0.02)  # In front of the boards.
        p = (a[0] + d[0] * u + d[1] * front, a[1] + d[1] * u - d[0] * front)
        louvre(mesh, p, (d[1], -d[0]), size, size * 1.15, roof.top + height * 0.42)


def louvre(mesh: MeshData, p: Point, out: Point, width: float, height: float, z: float) -> None:
    """A vent on a wall at ``p``, with its middle at height ``z``."""
    frame, deep = 0.05, 0.035
    d = (-out[1], out[0])
    half, tall = width / 2, height / 2

    def bar(u, size, low, high):
        slab(mesh, [(0.0, low), (deep, low), (deep, high), (0.0, high)],
             (p[0] + d[0] * u, p[1] + d[1] * u), out, size, TRIM)

    for s in (-1, 1):
        bar(s * (half - frame / 2), frame, z - tall, z + tall)
    bar(0.0, width - 2 * frame, z - tall, z - tall + frame)
    bar(0.0, width - 2 * frame, z + tall - frame, z + tall)
    inner = half - frame
    low, high = z - tall + frame, z + tall - frame

    def at(u, h):
        return (p[0] + out[0] * 0.004 + d[0] * u, p[1] + out[1] * 0.004 + d[1] * u, h)

    mesh.face([at(-inner, low), at(inner, low), at(inner, high), at(-inner, high)],
              (*out, 0.0), TRIM)
    count = max(3, round((high - low) / 0.07))
    step = (high - low) / count
    for k in range(count):
        h = low + step * k
        slab(mesh, [(0.005, h + step * 0.7), (0.028, h + step * 0.1), (0.028, h + step * 0.3),
                    (0.005, h + step * 0.9)], p, out, 2 * inner, TRIM)
