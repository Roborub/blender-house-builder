"""What carries rooms that hang over the storey below. No ``bpy``."""

from __future__ import annotations

import math

from .materials import PLASTER, TRIM, WALL
from .meshdata import MeshData
from .plan import Point
from .regions import Shape, spread

UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
SHARP = math.radians(30)  # Corners sharper than this get a pillar of their own.
LONGEST = 1.2  # How far brackets reach out.
ON_PILLARS = {"PILLARS", "POSTS", "ARCHES"}
ON_WALLS = {"BRACKETS", "CORBELS", "BEAMS"}


def add_supports(mesh: MeshData, shape: Shape, reach: list[float], outside: list[bool],
                 walls: list, style, top: float, ground) -> None:
    """Supports below one overhang.

    ``reach`` is how far each edge is from its outside, ``outside`` whether it's an outer
    edge. ``walls`` has the ends and half the width of each wall below, along the overhang.
    ``top`` is the height of the underside, and ``ground`` tells the height to stand on.
    """
    kind, size = style.support, style.support_size
    if kind in ON_PILLARS:
        for places in pillar_rows(shape, reach, outside, size, style.support_spacing):
            for p, stands in places:
                if stands:
                    _pillar(mesh, p, size, ground(p), top, round_shaft=kind == "PILLARS")
            if kind == "ARCHES":
                for (p, a), (q, b) in zip(places, places[1:]):
                    _arch(mesh, p, q, size, a, b, max(ground(p), ground(q)), top)
    elif kind == "SOLID":
        halves = {(p, q): half for p, q, half in walls}  # Stop where the walls below begin.
        ends = zip(shape.points, shape.points[1:] + shape.points[:1])
        reach = [r - halves.get(pair, 0.0) for r, pair in zip(reach, ends)]
        outline = spread(shape.points, reach)[0]
        for p, q, out in _outer_pieces(shape, reach, outside, outline):
            low = ground(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
            if top - low > 1e-3:
                mesh.face([(*p, low), (*q, low), (*q, top), (*p, top)], out, WALL)
    elif kind in ON_WALLS:
        for p, q, half in walls:
            _along_wall(mesh, shape, reach, p, q, half, style, top, ground)


def _outer_pieces(shape, reach, outside, outline):
    n = len(shape.points)
    numbers = spread(shape.points, reach)[1]
    for k, i in enumerate(numbers):
        p, q = outline[k], outline[(k + 1) % len(outline)]
        if i is not None and outside[i % n] and math.dist(p, q) > 1e-5:
            length = math.dist(p, q)
            yield p, q, ((q[1] - p[1]) / length, (p[0] - q[0]) / length, 0.0)


def pillar_rows(shape, reach, outside, size, spacing):
    """Rows of evenly spaced places along the outer edges, from corner to corner.

    Each place says whether a pillar stands there. At the ends next to a wall none does.
    """
    n = len(shape.points)
    inset, numbers = spread(
        shape.points, [r - size / 2 if out else 0.0 for r, out in zip(reach, outside)])
    lines = []
    for k, i in enumerate(numbers):
        p, q = inset[k], inset[(k + 1) % len(inset)]
        if i is None or not outside[i] or math.dist(p, q) < 1e-6:
            continue
        joined = lines and lines[-1]["edge"] == (i - 1) % n
        if joined and _turn(lines[-1]["points"][-2:], (p, q)) < SHARP:
            lines[-1]["points"].append(q)
            lines[-1]["edge"] = i
        else:
            lines.append({"first": i, "edge": i, "points": [p, q]})
    if len(lines) > 1 and lines[0]["first"] == 0 and lines[-1]["edge"] == n - 1:
        if _turn(lines[-1]["points"][-2:], lines[0]["points"][:2]) < SHARP:
            last = lines.pop()
            lines[0] = {"first": last["first"], "edge": lines[0]["edge"],
                        "points": last["points"] + lines[0]["points"][1:]}
    standing: list[Point] = []
    rows = []
    for line in lines:
        starts_free = outside[(line["first"] - 1) % n]
        ends_free = outside[(line["edge"] + 1) % n]
        row = []
        places = _evenly(line["points"], spacing)
        for k, p in enumerate(places):
            stands = (k > 0 or starts_free) and (k < len(places) - 1 or ends_free)
            if stands and any(math.dist(p, other) < size / 2 for other in standing):
                stands = False  # The row before ends in this corner.
            elif stands:
                standing.append(p)
            row.append((p, stands))
        rows.append(row)
    return rows


def _turn(before, after) -> float:
    (a, b), (c, d) = before, after
    u, v = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    return abs(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]))


def _evenly(points, spacing):
    lengths = [math.dist(p, q) for p, q in zip(points, points[1:])]
    total = sum(lengths)
    count = max(1, math.ceil(total / spacing - 1e-6))
    result = []
    for k in range(count + 1):
        along = total * k / count
        for (p, q), length in zip(zip(points, points[1:]), lengths):
            if along <= length + 1e-9:
                t = along / length
                result.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
                break
            along -= length
        else:
            result.append(points[-1])
    return result


def _ring(p, radius, count=16):
    return [(p[0] + radius * math.cos(math.tau * i / count),
             p[1] + radius * math.sin(math.tau * i / count)) for i in range(count)]


def _square(p, size):
    h = size / 2
    return [(p[0] - h, p[1] - h), (p[0] + h, p[1] - h), (p[0] + h, p[1] + h), (p[0] - h, p[1] + h)]


def _block(mesh, outline, low, high, material, ends=(True, True)):
    if ends[0]:
        mesh.face([(*p, low) for p in outline], DOWN, material)
    if ends[1]:
        mesh.face([(*p, high) for p in outline], UP, material)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        mesh.face([(*a, low), (*b, low), (*b, high), (*a, high)],
                  (b[1] - a[1], a[0] - b[0], 0.0), material)


def _pillar(mesh, p, size, low, high, round_shaft):
    """A shaft with a foot and a head. All three touch, so only the rims are open."""
    if high - low < 0.05:
        return
    end = min(size * 0.5, (high - low) / 4)
    _block(mesh, _square(p, size), low, low + end, TRIM, (False, True))
    shaft = _ring(p, size * 0.38) if round_shaft else _square(p, size * 0.75)
    _block(mesh, shaft, low + end, high - end, TRIM, (False, False))
    _block(mesh, _square(p, size), high - end, high, TRIM, (True, False))


def _slab(mesh, profile, origin, d, width, material):
    """An upright plate: a counter-clockwise outline along ``d`` and up, given a width."""
    n = (-d[1], d[0])

    def at(u, z, s):
        return (origin[0] + d[0] * u + n[0] * s * width / 2,
                origin[1] + d[1] * u + n[1] * s * width / 2, z)

    for s in (1, -1):
        mesh.face([at(u, z, s) for u, z in profile], (n[0] * s, n[1] * s, 0.0), material)
    for (u0, z0), (u1, z1) in zip(profile, profile[1:] + profile[:1]):
        out = (d[0] * (z1 - z0), d[1] * (z1 - z0), u0 - u1)
        mesh.face([at(u0, z0, 1), at(u0, z0, -1), at(u1, z1, -1), at(u1, z1, 1)], out, material)


def _arch(mesh, p, q, size, from_pillar, to_pillar, low, high):
    """The wall between two pillars, with a round arch cut out of it."""
    length = math.dist(p, q)
    d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
    u0 = size / 2
    u1 = length - size / 2
    rise = min((u1 - u0) / 2, (high - low) * 0.45)
    if u1 - u0 < 0.2:
        return
    crown = high - min(0.15, rise * 0.3)
    middle = (u0 + u1) / 2
    arc = [(middle - (u1 - u0) / 2 * math.cos(math.pi * i / 12),
            crown - rise + rise * math.sin(math.pi * i / 12)) for i in range(13)]
    _slab(mesh, [(u1, high), (u0, high), *arc], p, d, size * 0.7, PLASTER)


def _along_wall(mesh, shape, reach, p, q, half, style, top, ground):
    """Brackets, corbels or beams that stick out of the wall under an edge."""
    length = math.dist(p, q)
    if length < style.support_size:
        return
    d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
    n = (-d[1], d[0])  # Into the overhang.
    width = style.support_size * 0.4
    count = max(1, round(length / style.support_spacing))
    if count == 1 and length > 1.0:
        count = 2
    margin = min(0.25 + width, length / 2 - width / 2) if count > 1 else length / 2
    for k in range(count):
        along = margin + (length - 2 * margin) * k / max(1, count - 1)
        foot = (p[0] + d[0] * along, p[1] + d[1] * along)
        depth = _depth(shape, reach, foot, n) - half
        wall = (foot[0] + n[0] * half, foot[1] + n[1] * half)
        if depth < 0.1:
            continue
        room = top - ground(wall)
        if style.support == "BEAMS":
            out = depth - 0.05
            high = min(width * 1.4, room)
            _slab(mesh, [(0, top - high), (out - high / 2, top - high), (out, top - high / 2),
                         (out, top), (0, top)], wall, n, width, TRIM)
            continue
        out = min(depth - 0.05, LONGEST)
        tall = min(out, room, LONGEST)
        if style.support == "CORBELS":
            curve = [(out - out * math.sin(math.pi / 2 * i / 8) * 0.85,
                      top - tall * 0.2 - tall * 0.8 * (1 - math.cos(math.pi / 2 * i / 8)))
                     for i in range(9)]
            _slab(mesh, [(0, top), (0, top - tall), *curve[::-1], (out, top)], wall, n,
                  width * 1.5, TRIM)
            continue
        beam = width
        _slab(mesh, [(0, top - beam), (out, top - beam), (out, top), (0, top)], wall, n, width, TRIM)
        _slab(mesh, [(0, top - tall), (beam, top - tall), (beam, top - beam), (0, top - beam)],
              wall, n, width, TRIM)
        a = beam * 0.7  # The slanted brace, cut to fit the other two.
        _slab(mesh, [(beam, top - tall + 0.05), (out - 0.05, top - beam),
                     (out - 0.05 - a * 1.4, top - beam), (beam, top - tall + 0.05 + a * 1.4)],
              wall, n, width * 0.8, TRIM)


def _depth(shape, reach, p, n) -> float:
    """How far the overhang goes on from a point in a direction, up to its outside."""
    best = math.inf
    outline = spread(shape.points, reach)[0]
    start = (p[0] + n[0] * 0.01, p[1] + n[1] * 0.01)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        r, s = n, (b[0] - a[0], b[1] - a[1])
        det = r[0] * s[1] - r[1] * s[0]
        if abs(det) < 1e-9:
            continue
        x, y = a[0] - start[0], a[1] - start[1]
        t, u = (x * s[1] - y * s[0]) / det, (x * r[1] - y * r[0]) / det
        if t > 1e-6 and -1e-6 <= u <= 1 + 1e-6:
            best = min(best, t)
    return best + 0.01 if math.isfinite(best) else 0.0


def collision(shape: Shape, reach, outside, style, top, ground, pieces, prism) -> list[MeshData]:
    """Convex pieces for what a character can walk into."""
    if style.support in ON_PILLARS:
        return [
            prism(_square(p, style.support_size), ground(p), top)
            for row in pillar_rows(shape, reach, outside, style.support_size,
                                   style.support_spacing)
            for p, stands in row if stands and top - ground(p) > 0.05
        ]
    if style.support == "SOLID":
        outline = spread(shape.points, reach)[0]
        result = []
        for piece in pieces(Shape(outline, [], shape.holes)):
            low = ground(tuple(sum(p[k] for p in piece) / len(piece) for k in (0, 1)))
            if top - low > 0.05:
                result.append(prism(piece, low, top))
        return result
    return []
