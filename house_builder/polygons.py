"""Polygon tools: offsets, convex pieces and roof slopes. No ``bpy``."""

from __future__ import annotations

import math
from bisect import bisect_left
from functools import lru_cache

from .plan import Point, area, crossing, segment_position

TOLERANCE = 1e-4


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _directions(points):
    result = []
    for a, b in zip(points, points[1:] + points[:1]):
        length = math.dist(a, b)
        result.append(((b[0] - a[0]) / length, (b[1] - a[1]) / length))
    return result


def simplify(points: list[Point]) -> list[Point]:
    """Drop repeated points and points in the middle of a straight line."""
    points = list(points)
    i = 0
    while len(points) > 3 and i < len(points):
        a, p, b = points[i - 1], points[i], points[(i + 1) % len(points)]
        if math.dist(a, p) < TOLERANCE or math.dist(a, b) < TOLERANCE:
            points.pop(i)
            i = 0
        elif segment_position(p, a, b)[1] < TOLERANCE:
            points.pop(i)
            i = 0
        else:
            i += 1
    return points


def mitres(points: list[Point]) -> list[Point]:
    """How far each corner moves when every edge moves one metre to its left."""
    directions = _directions(points)
    result = []
    for i, d1 in enumerate(directions):
        d0 = directions[i - 1]
        scale = 1 / max(0.02, 1 + d0[0] * d1[0] + d0[1] * d1[1])
        result.append(((-d0[1] - d1[1]) * scale, (d0[0] + d1[0]) * scale))
    return result


def is_simple(points: list[Point]) -> bool:
    n = len(points)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            hit = crossing(points[i], points[(i + 1) % n], points[j], points[(j + 1) % n])
            if hit and -1e-6 <= hit[0] <= 1 + 1e-6 and -1e-6 <= hit[1] <= 1 + 1e-6:
                return False
    return True


def grow(points: list[Point], distance: float) -> list[Point]:
    """Move every edge of a counter-clockwise outline outwards.

    The distance shrinks when the outline would otherwise run into itself, such as
    in a narrow courtyard.
    """
    corners = mitres(points)
    for _ in range(8):
        grown = [(p[0] - m[0] * distance, p[1] - m[1] * distance) for p, m in zip(points, corners)]
        same_way = all(
            a[0] * b[0] + a[1] * b[1] > 0
            for a, b in zip(_directions(points), _directions(grown))
        )
        if same_way and is_simple(grown):
            return grown
        distance /= 2
    return list(points)


def clip(polygon: list[Point], p: Point, normal: Point) -> list[Point]:
    """The part of a convex polygon on the side of ``p`` that ``normal`` points to."""
    result = []
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        da = (a[0] - p[0]) * normal[0] + (a[1] - p[1]) * normal[1]
        db = (b[0] - p[0]) * normal[0] + (b[1] - p[1]) * normal[1]
        if da >= 0:
            result.append(a)
        if (da > 0 > db) or (da < 0 < db):
            t = da / (da - db)
            result.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    result = [q for i, q in enumerate(result) if math.dist(q, result[i - 1]) > 1e-6]
    return result if len(result) > 2 and area(result) > 1e-5 else []


def convex_hull(points: list[Point]) -> list[Point]:
    ordered = sorted(set(points))

    def half(run):
        chain = []
        for p in run:
            while len(chain) > 1 and _cross(chain[-2], chain[-1], p) <= 1e-9:
                chain.pop()
            chain.append(p)
        return chain[:-1]

    return half(ordered) + half(ordered[::-1])


def convex_pieces(points: list[Point]) -> list[list[Point]]:
    """Cut a counter-clockwise polygon into a few convex ones."""
    points = simplify(points)
    left = list(range(len(points)))
    pieces = []
    while len(left) > 3:
        best = None
        for k in range(len(left)):
            i, j, m = left[k - 1], left[k], left[(k + 1) % len(left)]
            a, b, c = points[i], points[j], points[m]
            if _cross(a, b, c) <= 1e-9:
                continue
            blocked = any(
                min(_cross(a, b, points[o]), _cross(b, c, points[o]), _cross(c, a, points[o]))
                >= -1e-9
                for o in left if points[o] not in (a, b, c)
            )
            if not blocked:
                best = k
                break
        if best is None:
            break
        pieces.append([left[best - 1], left[best], left[(best + 1) % len(left)]])
        left.pop(best)
    pieces.append(left)

    def join(p, q):
        for i in range(len(p)):
            a, b = p[i], p[(i + 1) % len(p)]
            for j in range(len(q)):
                if (q[j], q[(j + 1) % len(q)]) == (b, a):
                    merged = p[i + 1:] + p[:i + 1] + [q[(j + 2 + k) % len(q)]
                                                      for k in range(len(q) - 2)]
                    shape = [points[v] for v in merged]
                    n = len(shape)
                    if all(_cross(shape[k - 2], shape[k - 1], shape[k]) >= -1e-9
                           for k in range(n)):
                        return merged
        return None

    i = 0
    while i < len(pieces):
        for j in range(i + 1, len(pieces)):
            merged = join(pieces[i], pieces[j])
            if merged:
                pieces[i] = merged
                pieces.pop(j)
                i = -1
                break
        i += 1
    return [[points[v] for v in piece] for piece in pieces]


def gable_edges(points: list[Point]) -> set[int]:
    """The edges that look right as gables: the short ends of straight wings."""
    n = len(points)
    directions = _directions(points)
    lengths = [math.dist(points[i], points[(i + 1) % n]) for i in range(n)]
    chosen: set[int] = set()
    for i in sorted(range(n), key=lambda i: (round(lengths[i], 3), i)):
        before, after = (i - 1) % n, (i + 1) % n
        a, b, c = directions[before], directions[i], directions[after]
        square = abs(a[0] * b[0] + a[1] * b[1]) < 0.02 and a[0] * c[0] + a[1] * c[1] < -0.99
        convex = a[0] * b[1] - a[1] * b[0] > 0 and b[0] * c[1] - b[1] * c[0] > 0
        shortest = lengths[i] <= min(lengths[before], lengths[after]) + 1e-3
        if square and convex and shortest and not {before, after} & chosen:
            chosen.add(i)
    return chosen


def roof_slopes(points: list[Point], gables: set[int] = frozenset(),
                speeds: list[float] | None = None):
    """Faces of a roof that rises from every edge, one metre up per metre in.

    ``points`` is a counter-clockwise outline. Edges in ``gables`` get an upright
    face instead of a slope. ``speeds`` has the metres in per metre up where they differ.
    Returns ``(edge, corners)`` pairs with 3D corners.

    The outline shrinks inwards step by step. Each step ends when an edge shrinks to
    nothing or a corner runs into another edge, and the outline may then fall apart
    into several. The area an edge sweeps over is its roof face.
    """
    found = _known_slopes(tuple(points), frozenset(gables), speeds and tuple(speeds))
    if found is None:
        raise ValueError("These slopes don't meet")
    return [(edge, list(corners)) for edge, corners in found]


@lru_cache(512)
def _known_slopes(points, gables, speeds):
    try:
        return _roof_slopes(list(points), gables, speeds)
    except (ValueError, ZeroDivisionError):
        return None


def _roof_slopes(points, gables, speeds):
    directions = _directions(points)
    normals = [(-d[1], d[0]) for d in directions]
    speeds = [0.0 if i in gables else speeds[i] if speeds else 1.0 for i in range(len(points))]

    def velocity(e0, e1):
        n0, n1 = normals[e0], normals[e1]
        det = n0[0] * n1[1] - n0[1] * n1[0]
        if abs(det) < 1e-6:
            speed = min(speeds[e0], speeds[e1])
            return (n1[0] * speed, n1[1] * speed)
        return (
            (speeds[e0] * n1[1] - speeds[e1] * n0[1]) / det,
            (n0[0] * speeds[e1] - n1[0] * speeds[e0]) / det,
        )

    corners: list[tuple[float, float, float]] = []

    def corner(p, height):
        q = (p[0], p[1], height)
        for i, c in enumerate(corners):
            if math.dist(q, c) < 3 * TOLERANCE:
                return i
        corners.append(q)
        return len(corners) - 1

    swept: dict[int, list[list[int]]] = {}
    loops = [[(p, i) for i, p in enumerate(points)]]
    height = 0.0
    stuck = 0
    for _ in range(20 * len(points) + 20):
        if not loops:
            break
        moves = [
            [velocity(loop[k - 1][1], loop[k][1]) for k in range(len(loop))] for loop in loops
        ]
        step = min(_next_event(l, m, directions, normals, speeds) for l, m in zip(loops, moves))
        if not math.isfinite(step):
            raise ValueError("This outline is too irregular for a pitched roof")
        stuck = stuck + 1 if step < 1e-9 else 0
        if stuck > 3:  # A corner rests on an edge without crossing it, so nudge it on.
            step = TOLERANCE / 4
            if stuck > 40:
                raise ValueError("This outline is too irregular for a pitched roof")
        following = []
        for loop, move in zip(loops, moves):
            moved = [
                ((p[0] + v[0] * step, p[1] + v[1] * step), e) for (p, e), v in zip(loop, move)
            ]
            for k in range(len(loop)):
                j = (k + 1) % len(loop)
                face = [corner(loop[k][0], height), corner(loop[j][0], height),
                        corner(moved[j][0], height + step), corner(moved[k][0], height + step)]
                face = [v for i, v in enumerate(face) if v != face[i - 1]]
                if len(face) > 2:
                    swept.setdefault(loop[k][1], []).append(face)
            following += _untangle(moved)
        loops = following
        height += step
    else:
        raise ValueError("This outline is too irregular for a pitched roof")
    return _join_faces(swept, corners)


def _next_event(loop, move, directions, normals, speeds) -> float:
    n = len(loop)
    soonest = math.inf
    for k in range(n):
        j = (k + 1) % n
        d = directions[loop[k][1]]
        length = (loop[j][0][0] - loop[k][0][0]) * d[0] + (loop[j][0][1] - loop[k][0][1]) * d[1]
        rate = (move[j][0] - move[k][0]) * d[0] + (move[j][1] - move[k][1]) * d[1]
        if rate < -1e-9:
            soonest = min(soonest, max(0.0, -length / rate))
    for k in range(n):
        d0, d1 = directions[loop[k - 1][1]], directions[loop[k][1]]
        if d0[0] * d1[1] - d0[1] * d1[0] > -1e-6:
            continue  # Only inward corners can run into another edge.
        p, v = loop[k][0], move[k]
        for i in range(n):
            j = (i + 1) % n
            if k in (i, j):
                continue
            e = loop[i][1]
            normal, d = normals[e], directions[e]
            a, b = loop[i][0], loop[j][0]
            gap = (p[0] - a[0]) * normal[0] + (p[1] - a[1]) * normal[1]
            rate = v[0] * normal[0] + v[1] * normal[1] - speeds[e]
            if gap < -TOLERANCE or rate > -1e-9:
                continue
            step = max(0.0, -gap / rate)
            if step >= soonest:
                continue
            x = (p[0] + v[0] * step) * d[0] + (p[1] + v[1] * step) * d[1]
            low = (a[0] + move[i][0] * step) * d[0] + (a[1] + move[i][1] * step) * d[1]
            high = (b[0] + move[j][0] * step) * d[0] + (b[1] + move[j][1] * step) * d[1]
            if low - TOLERANCE <= x <= high + TOLERANCE:
                soonest = step
    return soonest


def _untangle(loop):
    """Split an outline that touches itself, and drop the parts with no area."""
    loop = [
        (p, e) for k, (p, e) in enumerate(loop)
        if math.dist(p, loop[(k + 1) % len(loop)][0]) > TOLERANCE
    ]
    if len(loop) < 3 or abs(area([p for p, _ in loop])) < TOLERANCE**2:
        return []
    k = 0
    while k < len(loop):
        a, b = loop[k][0], loop[(k + 1) % len(loop)][0]
        length = math.dist(a, b)
        inner = []
        for p, _ in loop:
            along, away = segment_position(p, a, b)
            if away < TOLERANCE and TOLERANCE < along < length - TOLERANCE:
                inner.append((along, p))
        for offset, (_, p) in enumerate(sorted(inner)):
            loop.insert(k + 1 + offset, (p, loop[k][1]))
        k += 1 + len(inner)
    for i in range(len(loop)):
        for j in range(i + 2, len(loop)):
            if (i, j) != (0, len(loop) - 1) and math.dist(loop[i][0], loop[j][0]) < 2 * TOLERANCE:
                return _untangle(loop[i:j]) + _untangle(loop[j:] + loop[:i])
    return [loop]


def _with_corners_between(face, corners, by_height):
    """Add the corners that other faces have along this face's edges."""
    heights = [corners[v][2] for v in face]
    first = bisect_left(by_height, (min(heights) - TOLERANCE, -1))
    last = bisect_left(by_height, (max(heights) + TOLERANCE, -1))
    near = [i for _, i in by_height[first:last]]
    result = []
    for a, b in zip(face, face[1:] + face[:1]):
        length = math.dist(corners[a], corners[b])
        between = []
        for i in near:
            c = corners[i]
            along = math.dist(corners[a], c)
            if i not in (a, b) and along + math.dist(c, corners[b]) < length + 1e-7:
                between.append((along, i))
        result += [a, *(i for _, i in sorted(between))]
    return result


def _join_faces(swept, corners):
    """Join the strips each edge swept into one face, without needless corners."""
    faces = []
    by_height = sorted((c[2], i) for i, c in enumerate(corners))
    for edge, strips in swept.items():
        strips = [_with_corners_between(strip, corners, by_height) for strip in strips]
        border = set()
        for strip in strips:
            for a, b in zip(strip, strip[1:] + strip[:1]):
                if (b, a) in border:
                    border.remove((b, a))
                else:
                    border.add((a, b))
        following = dict(border)
        if len(following) != len(border):  # The face touches itself in a corner.
            faces += [(edge, strip) for strip in strips]
            continue
        while following:
            start, v = following.popitem()
            face = [start]
            while v != start:
                face.append(v)
                v = following.pop(v)
            if len(face) > 2:
                faces.append((edge, face))

    needed = set()
    for _, face in faces:
        for i, v in enumerate(face):
            a, p, b = corners[face[i - 1]], corners[v], corners[face[(i + 1) % len(face)]]
            u = [q - r for q, r in zip(p, a)]
            w = [q - r for q, r in zip(b, p)]
            bend = math.hypot(
                u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]
            )
            turns_back = sum(q * r for q, r in zip(u, w)) < 0
            if turns_back or bend > 3 * TOLERANCE * math.dist(a, b):
                needed.add(v)
    result = []
    for edge, face in faces:
        face = [corners[v] for v in face if v in needed]
        if len(face) > 2:
            result.append((edge, face))
    return result
