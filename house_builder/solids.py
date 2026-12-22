"""Simple closed shapes that several parts of a building are made of. No ``bpy``."""

from __future__ import annotations

import math

from .materials import PILLAR, WALL
from .meshdata import MeshData
from .plan import area
from .polygons import simplify

UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)


def ring(p, radius, count=16):
    return [(p[0] + radius * math.cos(math.tau * i / count),
             p[1] + radius * math.sin(math.tau * i / count)) for i in range(count)]


def square(p, size, d=(1.0, 0.0)):
    """A square around a point, with two sides along ``d``."""
    h = size / 2
    return [(p[0] + d[0] * u * h - d[1] * v * h, p[1] + d[1] * u * h + d[0] * v * h)
            for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def rectangle(origin, d, u0, u1, v0, v1):
    """A counter-clockwise rectangle, in metres along ``d`` and to its left."""
    return [(origin[0] + d[0] * u - d[1] * v, origin[1] + d[1] * u + d[0] * v)
            for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]


def block(mesh, outline, low, high, material, ends=(True, True)):
    if ends[0]:
        mesh.face([(*p, low) for p in outline], DOWN, material)
    if ends[1]:
        mesh.face([(*p, high) for p in outline], UP, material)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        mesh.face([(*a, low), (*b, low), (*b, high), (*a, high)],
                  (b[1] - a[1], a[0] - b[0], 0.0), material)


def pillar(mesh, p, size, low, high, round_shaft, d=(1.0, 0.0)):
    """A shaft with a foot and a head. All three touch, so only the rims are open."""
    if high - low < 0.05:
        return
    end = min(size * 0.5, (high - low) / 4)
    block(mesh, square(p, size, d), low, low + end, PILLAR, (False, True))
    shaft = ring(p, size * 0.38) if round_shaft else square(p, size * 0.75, d)
    block(mesh, shaft, low + end, high - end, PILLAR, (False, False))
    block(mesh, square(p, size, d), high - end, high, PILLAR, (True, False))


def slab(mesh, profile, origin, d, width, material):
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


def frustum(mesh, lower, upper, low, high, material, ends=(True, True)):
    """A block whose top outline differs from its bottom one. Both have matching corners."""
    if ends[0]:
        mesh.face([(*p, low) for p in lower], DOWN, material)
    if ends[1]:
        mesh.face([(*p, high) for p in upper], UP, material)
    n = len(lower)
    for i in range(n):
        j = (i + 1) % n
        a, b = lower[i], lower[j]
        mesh.face([(*a, low), (*b, low), (*upper[j], high), (*upper[i], high)],
                  (b[1] - a[1], a[0] - b[0], 0.0), material)


def tube(mesh, path, origin, d, width, depth, material):
    """A square pipe along a path of (distance along ``d``, height) points."""
    offsets = []
    for i in range(len(path)):
        normals = []
        for a, b in zip(path[max(0, i - 1):i + 1], path[max(1, i):i + 2]):
            length = math.dist(a, b)
            normals.append((-(b[1] - a[1]) / length, (b[0] - a[0]) / length))
        m, n = normals[0], normals[-1]
        size = depth / 2 / max(0.3, (1 + m[0] * n[0] + m[1] * n[1]) / 2)
        offsets.append(((m[0] + n[0]) / 2 * size, (m[1] + n[1]) / 2 * size))
    left = [(p[0] + o[0], p[1] + o[1]) for p, o in zip(path, offsets)]
    right = [(p[0] - o[0], p[1] - o[1]) for p, o in zip(path, offsets)]
    side = (-d[1], d[0])

    def at(p, s):
        return (origin[0] + d[0] * p[0] + side[0] * s * width / 2,
                origin[1] + d[1] * p[0] + side[1] * s * width / 2, p[1])

    for i in range(len(path) - 1):
        j = i + 1
        for s in (1, -1):
            mesh.face([at(right[i], s), at(right[j], s), at(left[j], s), at(left[i], s)],
                      (side[0] * s, side[1] * s, 0.0), material)
        for line, sign in ((left, 1), (right, -1)):
            a, b = line[i], line[j]
            out = (-(b[1] - a[1]) * sign, (b[0] - a[0]) * sign)
            mesh.face([at(a, 1), at(a, -1), at(b, -1), at(b, 1)],
                      (d[0] * out[0], d[1] * out[0], out[1]), material)
    for i, j in ((0, 1), (-1, -2)):
        out = (path[i][0] - path[j][0], path[i][1] - path[j][1])
        mesh.face([at(left[i], 1), at(left[i], -1), at(right[i], -1), at(right[i], 1)],
                  (d[0] * out[0], d[1] * out[0], out[1]), material)


def prism(outline, low: float, high: float) -> MeshData:
    """A closed upright block with a convex outline."""
    mesh = MeshData()
    points = simplify(outline)
    if area(points) < 0:
        points = points[::-1]
    mesh.face([(*p, low) for p in points], DOWN, WALL)
    mesh.face([(*p, high) for p in points], UP, WALL)
    for a, b in zip(points, points[1:] + points[:1]):
        outward = (b[1] - a[1], a[0] - b[0], 0.0)
        mesh.face([(*a, low), (*b, low), (*b, high), (*a, high)], outward, WALL)
    return mesh
