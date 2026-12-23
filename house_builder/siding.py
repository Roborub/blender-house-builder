"""Boards on the outside walls, built around doors and windows. No ``bpy``."""

from __future__ import annotations

import math

from .attic import cut_at, without
from .exterior_params import ExteriorParams
from .materials import TRIM, WALL
from .meshdata import MeshData
from .openings import Hole, holes_on
from .plan import Layout, area
from .polygons import clip, convex_pieces, mitres, simplify
from .regions import spread

UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
BATTEN = (0.05, 0.02)  # Width and depth of an upright strip.
BOARD_DEPTH = 0.028  # Of a corner board, so that it covers the ends of the boards.
SHARP = math.radians(25)  # Corners that turn less than this get no corner board.


def _profile(kind: str, size: float):
    """One board, from its bottom to its top, as (height, distance from the wall)."""
    if kind == "LAP":
        return [(0.0, 0.018), (size, 0.004)]
    if kind == "SHIPLAP":
        groove = min(0.012, size * 0.2)
        return [(0.0, 0.003), (groove * 0.5, 0.003), (groove, 0.014), (size, 0.014)]
    bulge = min(0.05, size * 0.3)
    return [(size * k / 6, 0.006 + bulge * math.sin(math.pi * k / 6) ** 0.7) for k in range(7)]


def _outside_edges(layout: Layout):
    """Straight pieces of the outside of the house: loop corners, numbers, side and height."""
    for loop in layout.outsides:
        if layout.enclosing_room(loop):
            continue
        edges = [
            e for e, after in zip(loop.outline, loop.outline[1:] + loop.outline[:1])
            if math.dist(e.start, after.start) > 1e-4
        ]
        if len(edges) < 3:
            continue
        points = [e.start for e in edges]
        used = [e.side is not None and layout.is_inside((e.side[0], 1 - e.side[1])) for e in edges]
        yield points, edges, used


def _covered(holes: list[Hole], placed, layout: Layout, side):
    """Each hole's box with its surround and sill, in metres along and up."""
    length = layout.plan.length(layout.plan.walls[side[0]])
    boxes = []
    for p in placed:
        if p.wall == side[0] and not p.problem:
            u0, u1 = p.extent(side[1], length)
            wide, below, above = p.cover()
            boxes.append((u0 - wide, u1 + wide, p.z0 - below, p.z1 + above))
    return boxes


def width_at(hole: Hole, z: float):
    """Where a hole starts and ends at a height."""
    us = []
    for a, b in zip(hole.outline, hole.outline[1:] + hole.outline[:1]):
        low, high = min(a[1], b[1]), max(a[1], b[1])
        if low - 1e-7 <= z <= high + 1e-7:
            if high - low < 1e-7:
                us += [a[0], b[0]]
            else:
                us.append(a[0] + (b[0] - a[0]) * (z - a[1]) / (b[1] - a[1]))
    return (min(us), max(us)) if us else None


def add_siding(mesh: MeshData, layout: Layout, base: float, placed, params: ExteriorParams):
    kind = params.siding
    if kind == "NONE":
        return
    for points, edges, used in _outside_edges(layout):
        corners = mitres(points)
        n = len(points)
        for i, e in enumerate(edges):
            if not used[i]:
                continue
            a, d = layout.start(e.side), layout.direction(e.side)
            out = (-d[1], d[0])
            j = (i + 1) % n
            ends = [(p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1] for p in (points[i], points[j])]
            slants = [corners[k][0] * d[0] + corners[k][1] * d[1] for k in (i, j)]
            half = layout.plan.walls[e.side[0]].thickness / 2

            def at(u, z, depth, a=a, d=d, out=out, half=half):
                away = half + depth
                return (a[0] + d[0] * u + out[0] * away, a[1] + d[1] * u + out[1] * away, z)

            holes = holes_on(layout.plan, placed, e.side)
            if kind == "BATTENS":
                boxes = _covered(holes, placed, layout, e.side)
                _battens(mesh, at, d, out, ends, base, e.height, boxes, params.siding_size,
                         a[0] * d[0] + a[1] * d[1])
                continue
            boxes = _covered(holes, placed, layout, e.side) if kind == "LOGS" else None
            _boards(mesh, at, d, out, ends, slants, base, e.height, holes, boxes,
                    _profile(kind, params.siding_size), params.siding_size)


def _boards(mesh, at, d, out, ends, slants, base, top, holes, boxes, profile, size):
    """Rows of boards. With ``boxes`` they end at those, or else at the holes themselves."""
    count = max(1, round((top - base) / size))
    scale = (top - base) / count / size
    lines = [(base + (row * size + h) * scale, depth)
             for row in range(count) for h, depth in profile]
    if boxes is None:
        cuts = {z for h in holes for z in (*h.levels, *(p[1] for p in h.outline))}
    else:
        cuts = {z for b in boxes for z in b[2:]}

    def limits(depth):
        return ends[0] + slants[0] * depth, ends[1] + slants[1] * depth

    def gaps(z, middle):
        """The holes at a height, as a start and an end. ``middle`` tells which holes count."""
        if boxes is not None:
            return [(b[0], b[1]) for b in boxes if b[2] < middle < b[3]]
        return [width_at(h, z) for h in holes if h.z0 < middle < h.z1]

    def faces(z0, d0, z1, d1, normal):
        """What is left of a strip between the holes."""
        middle = (z0 + z1) / 2
        lower, upper = gaps(z0, middle), gaps(z1, middle)
        if None in lower or None in upper:
            return
        starts = [limits(d0)[0], *(g[1] for g in lower)]
        stops = [*(g[0] for g in lower), limits(d0)[1]]
        starts1 = [limits(d1)[0], *(g[1] for g in upper)]
        stops1 = [*(g[0] for g in upper), limits(d1)[1]]
        for u0, u1, v0, v1 in zip(starts, stops, starts1, stops1):
            corners = [(u0, z0, d0), (u1, z0, d0), (v1, z1, d1), (v0, z1, d1)]
            if u1 - u0 < -1e-6 or v1 - v0 < -1e-6 or max(u1 - u0, v1 - v0) < 1e-3:
                continue
            face = [at(*c) for c in corners]
            face = [p for k, p in enumerate(face) if math.dist(p, face[k - 1]) > 1e-5]
            if len(face) > 2:
                mesh.face(face, normal, WALL)
        if boxes is not None and z1 - z0 > 1e-6:  # The cut ends of logs.
            for u, sign in [(g[0], 1) for g in lower] + [(g[1], -1) for g in lower]:
                if limits(0.0)[0] < u < limits(0.0)[1]:
                    face = [at(u, z0, 0.0), at(u, z0, d0), at(u, z1, d1), at(u, z1, 0.0)]
                    mesh.face(face, (d[0] * sign, d[1] * sign, 0.0), WALL)

    faces(base - 1e-9, 0.0, base, lines[0][1], DOWN)
    for (z0, d0), (z1, d1) in zip(lines, lines[1:]):
        if z1 - z0 < 1e-6:
            if abs(d1 - d0) > 1e-6:
                faces(z0 - 1e-9, d0, z0 + 1e-9, d1, DOWN if d1 > d0 else UP)
            continue
        steps = [z0, *sorted(z for z in cuts if z0 + 1e-4 < z < z1 - 1e-4), z1]
        for low, high in zip(steps, steps[1:]):
            if high - low < 1e-4:
                continue
            e0, e1 = (d0 + (d1 - d0) * (z - z0) / (z1 - z0) for z in (low, high))
            slant = (d0 - d1) / (z1 - z0)
            faces(low, e0, high, e1, (out[0], out[1], slant))
    faces(top - 1e-9, lines[-1][1], top, 0.0, UP)
    if boxes:  # Above and below the holes the logs are cut level.
        for u0, u1, z0, z1 in boxes:
            for z, normal in ((z0, UP), (z1, DOWN)):
                if not base + 1e-3 < z < top - 1e-3:
                    continue
                depth = next(d0 + (d1 - d0) * (z - y0) / (y1 - y0) for (y0, d0), (y1, d1)
                             in zip(lines, lines[1:]) if y1 - y0 > 1e-6 and y0 <= z <= y1)
                low, high = max(u0, limits(0.0)[0]), min(u1, limits(0.0)[1])
                if high - low > 1e-3:
                    mesh.face([at(low, z, 0.0), at(high, z, 0.0), at(high, z, depth),
                               at(low, z, depth)], normal, WALL)


def _battens(mesh, at, d, out, ends, base, top, boxes, spacing, first):
    width, depth = BATTEN
    for u in _batten_places(ends, spacing, first):
        u0, u1 = u - width / 2, u + width / 2
        low = base
        for z0, z1 in sorted((min(b[2], top), b[3]) for b in boxes if b[0] < u1 and b[1] > u0):
            if z0 - low > 0.02:
                _strip(mesh, at, d, out, u0, u1, low, z0, depth)
            low = max(low, z1)
        if top - low > 0.02:
            _strip(mesh, at, d, out, u0, u1, low, top, depth)


def _batten_places(ends, spacing, first: float) -> list[float]:
    """Every so far from the origin, so that those of a gable go on from those of its wall.

    ``first`` is how far along from the origin zero is.
    """
    low, high = (first + e + side for e, side in zip(ends, (BATTEN[0] / 2, -BATTEN[0] / 2)))
    return [k * spacing - first
            for k in range(math.ceil(low / spacing), math.floor(high / spacing) + 1)]


def _strip(mesh, at, d, out, u0, u1, z0, z1, depth):
    mesh.face([at(u0, z0, depth), at(u1, z0, depth), at(u1, z1, depth), at(u0, z1, depth)],
              (*out, 0.0), WALL)
    for u, sign in ((u0, -1), (u1, 1)):
        mesh.face([at(u, z0, 0.0), at(u, z0, depth), at(u, z1, depth), at(u, z1, 0.0)],
                  (d[0] * sign, d[1] * sign, 0.0), WALL)
    for z, normal in ((z0, DOWN), (z1, UP)):
        mesh.face([at(u0, z, 0.0), at(u1, z, 0.0), at(u1, z, depth), at(u0, z, depth)], normal,
                  WALL)


def add_corner_boards(mesh: MeshData, layout: Layout, base: float, params: ExteriorParams):
    if not params.corner_boards or params.siding not in {"LAP", "SHIPLAP", "BATTENS"}:
        return
    for points, edges, used in _outside_edges(layout):
        corners = mitres(points)
        n = len(points)
        for i in range(n):
            if not (used[i - 1] and used[i]):
                continue
            p, a, b = points[i], points[i - 1], points[(i + 1) % n]
            before, after = math.dist(a, p), math.dist(p, b)
            u = ((p[0] - a[0]) / before, (p[1] - a[1]) / before)
            v = ((b[0] - p[0]) / after, (b[1] - p[1]) / after)
            if abs(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])) < SHARP:
                continue
            tip = (p[0] + corners[i][0] * BOARD_DEPTH, p[1] + corners[i][1] * BOARD_DEPTH)
            for d, length, sign, top in ((u, before, -1, edges[i - 1].height),
                                         (v, after, 1, edges[i].height)):
                size = min(params.corner_width, length * 0.4) * sign
                out = (-d[1], d[0])
                foot = (p[0] + d[0] * size, p[1] + d[1] * size)
                tops = {q: next(filter(None, (s.height(q) for s in layout.sheets)), top)
                        for q in (tip, foot)}  # Up to a roof that was shaped by hand.
                front = (foot[0] + out[0] * BOARD_DEPTH, foot[1] + out[1] * BOARD_DEPTH)
                tops[front] = tops[foot]
                for q, r, normal in ((tip, front, out), (front, foot, (d[0] * sign, d[1] * sign))):
                    mesh.face([(*q, base), (*r, base), (*r, tops[r]), (*q, tops[q])],
                              (*normal, 0.0), TRIM)
                for z, normal in ((base, DOWN), (top, UP)):
                    if z == base or tops[tip] == tops[foot] == top:
                        mesh.face([(*q, z) for q in (p, tip, front, foot)], normal, TRIM)


# Gables

RAKE = (0.14, 0.035)  # Width and depth of the boards along the slopes.


def add_gable_siding(mesh: MeshData, roof, params: ExteriorParams, tall=()) -> None:
    """The same boards on the upright ends of a roof, with a board along each slope."""
    if params.siding == "NONE" or not roof.slope:
        return
    for i, corners in roof.slopes:
        if i not in roof.gables or not roof.free[i]:
            continue
        a, b = roof.edge[i], roof.edge[(i + 1) % len(roof.edge)]
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        out = (d[1], -d[0])

        def at(p, depth, a=a, d=d, out=out):
            return (a[0] + d[0] * p[0] + out[0] * depth, a[1] + d[1] * p[0] + out[1] * depth, p[1])

        base = roof.low if i in roof.rakes else roof.top
        shape = simplify([((x - a[0]) * d[0] + (y - a[1]) * d[1], base + h * roof.slope)
                          for x, y, h in corners])
        shape = shape if area(shape) > 0 else shape[::-1]
        cut = cut_at(tall, a, out)
        first = cut.flat((*a, 0.0))[0] if cut else 0.0
        turn = 1.0 if cut and cut.along[0] * d[0] + cut.along[1] * d[1] > 0 else -1.0
        boxes = [sorted(((b[0] - first) * turn, (b[1] - first) * turn)) + [b[2], b[3]]
                 for b in cut.boxes] if cut else []
        around = [[(u0, z0), (u1, z0), (u1, z1), (u0, z1)] for u0, u1, z0, z1 in boxes]
        for piece in without(shape, around) if boxes else convex_pieces(shape):
            _gable_boards(mesh, at, d, out, piece, base, params, [p[0] for p in shape],
                          a[0] * d[0] + a[1] * d[1])
        ends = list(zip(shape, shape[1:] + shape[:1]))
        # Not along the wall below, nor up the sides, where corner boards go.
        level = [abs(q[1] - p[1]) < 1e-4 or abs(q[0] - p[0]) < 1e-4 for p, q in ends]
        inner = spread(shape, [0.0 if low else -RAKE[0] for low in level])[0]
        if len(inner) != len(shape) or area(inner) < 0.05:
            continue
        for k, low in enumerate(level):
            j = (k + 1) % len(shape)
            if low:
                continue
            face = [shape[k], shape[j], inner[j], inner[k]]
            mesh.face([at(p, RAKE[1]) for p in face], (*out, 0.0), TRIM)
            for p, q, sign in ((shape[k], shape[j], 1), (inner[k], inner[j], -1)):
                normal = ((q[1] - p[1]) * sign, (p[0] - q[0]) * sign)
                mesh.face([at(p, 0.0), at(q, 0.0), at(q, RAKE[1]), at(p, RAKE[1])],
                          (d[0] * normal[0], d[1] * normal[0], normal[1]), TRIM)


def add_boards(mesh: MeshData, at, d, shape, boxes, params: ExteriorParams) -> None:
    """Siding on any upright shape, but not on the ``boxes``. ``at`` takes a point and a depth."""
    if params.siding == "NONE":
        return
    around = [[(u0, z0), (u1, z0), (u1, z1), (u0, z1)] for u0, u1, z0, z1 in boxes]
    us, base = [p[0] for p in shape], min(p[1] for p in shape)
    for piece in without(shape, around) if boxes else convex_pieces(shape):
        _gable_boards(mesh, at, d, (d[1], -d[0]), piece, base, params, us, 0.0)


def _gable_boards(mesh, at, d, out, shape, base, params, us, first):
    top = max(p[1] for p in shape)
    size = params.siding_size
    if params.siding == "BATTENS":
        width, depth = BATTEN
        for u in _batten_places((min(us), max(us)), size, first):
            strip = clip(clip(shape, (u - width / 2, 0.0), (1.0, 0.0)), (u + width / 2, 0.0),
                         (-1.0, 0.0))
            if len(strip) > 2 and abs(area(strip)) > 1e-3:
                mesh.face([at(p, depth) for p in strip], (*out, 0.0), WALL)
                for p, q in zip(strip, strip[1:] + strip[:1]):
                    if abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) > 1e-3:
                        sign = 1 if p[0] > u else -1
                        mesh.face([at(p, 0.0), at(q, 0.0), at(q, depth), at(p, depth)],
                                  (d[0] * sign, d[1] * sign, 0.0), WALL)
        return
    profile = _profile(params.siding, size)
    before = 0.0
    for row in range(math.ceil((top - base) / size)):
        for (h0, d0), (h1, d1) in zip(profile, profile[1:]):
            low, high = base + row * size + h0, base + row * size + h1
            strip = clip(clip(shape, (0.0, low), (0.0, 1.0)), (0.0, high), (0.0, -1.0))
            strip = [p for k, p in enumerate(strip) if math.dist(p, strip[k - 1]) > 1e-4]
            if len(strip) < 3 or abs(area(strip)) < 1e-4:
                continue
            foot = [p for p in strip if p[1] < low + 1e-5]
            if abs(d0 - before) > 1e-6 and len(foot) == 2:
                mesh.face([at(foot[0], before), at(foot[1], before), at(foot[1], d0),
                           at(foot[0], d0)], DOWN if d0 > before else UP, WALL)
            rise = (d1 - d0) / (h1 - h0)
            mesh.face([at(p, d0 + (p[1] - low) * rise) for p in strip], (*out, -rise), WALL)
            before = d1
