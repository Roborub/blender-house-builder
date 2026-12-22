"""Roof vents, and fireplaces with their chimneys. No ``bpy``.

A vent stands at the origin. A fireplace has the wall behind it: x runs along the wall, y
into the room, and y = 0 is the wall's surface.
"""

from __future__ import annotations

import math

from .exterior_params import FireplaceParams, VentParams
from .materials import CHIMNEY, FIREPLACE, FLOOR, METAL, SOOT, TRIM, choices
from .meshdata import MeshData
from .solids import DOWN, UP, block, frustum, rectangle, ring, slab, tube

POT = (0.1, 0.35)  # Radius and height of a chimney pot.


def vent_mesh(params: VentParams, slope: float) -> MeshData:
    """A vent on a roof that rises by ``slope`` per metre along +Y."""
    mesh = MeshData()
    size, height = params.size, params.height
    half = size / 2
    sunk = -half * slope - 0.03
    if params.shape == "BOX":
        # The body and a hood that is open on its lower side.
        def side(u0, u1, z0, z1):
            return [(u0, z0 + u0 * slope), (u1, z0 + u1 * slope), (u1, z1 + u1 * slope),
                    (u0, z1 + u0 * slope)]

        slab(mesh, side(-half, half, -0.03, height * 0.6), (0.0, 0.0), (0.0, 1.0), size * 0.8, METAL)
        slab(mesh, side(-half * 1.35, half * 1.15, height * 0.6, height), (0.0, 0.0), (0.0, 1.0),
             size * 1.15, METAL)
    elif params.shape == "PIPE":
        radius = min(half, 0.3)
        block(mesh, ring((0.0, 0.0), radius, 12), sunk, height, METAL, (False, False))
        inner = ring((0.0, 0.0), radius * 0.8, 12)
        outer = ring((0.0, 0.0), radius, 12)
        for k in range(12):
            j = (k + 1) % 12
            mesh.face([(*outer[k], height), (*outer[j], height), (*inner[j], height),
                       (*inner[k], height)], UP, METAL)
        mesh.face([(*p, height - 0.02) for p in inner], UP, METAL)
        frustum(mesh, ring((0.0, 0.0), radius * 1.9, 12), ring((0.0, 0.0), radius, 12), sunk,
                0.06 + radius * slope, METAL, (False, False))
    elif params.shape == "TURBINE":
        neck = height * 0.35
        block(mesh, ring((0.0, 0.0), half * 0.6, 12), sunk, neck, METAL, (False, False))
        levels = [(neck, 0.6), (neck + (height - neck) * 0.3, 1.0),
                  (neck + (height - neck) * 0.7, 1.0), (height, 0.45)]
        for (z0, r0), (z1, r1) in zip(levels, levels[1:]):
            frustum(mesh, ring((0.0, 0.0), half * r0, 12), ring((0.0, 0.0), half * r1, 12), z0, z1,
                    METAL, (False, False))
        mesh.face([(*p, neck) for p in ring((0.0, 0.0), half * 0.6, 12)], DOWN, METAL)
        mesh.face([(*p, height) for p in ring((0.0, 0.0), half * 0.45, 12)], UP, METAL)
        for k in range(12):  # Blades.
            angle = math.tau * (k + 0.5) / 12
            d = (math.cos(angle), math.sin(angle))
            low, high = levels[1][0], levels[2][0]
            slab(mesh, [(half * 0.94, low), (half * 1.06, low), (half * 1.06, high),
                        (half * 0.94, high)], (0.0, 0.0), d, 0.012, METAL)
    else:
        bend = max(height - half, height * 0.5)
        path = [(0.0, sunk), (0.0, bend), (-half * 0.9, height), (-size * 1.4, height),
                (-size * 1.9, bend + 0.02)]
        tube(mesh, path, (0.0, 0.0), (0.0, 1.0), size, size * 0.8, METAL)
    mesh.paint(choices(params))
    return mesh


# Fireplaces


def fireplace_mesh(p: FireplaceParams, ceiling: float) -> MeshData:
    """The part inside the room."""
    mesh = MeshData()
    half = p.width / 2
    top = ceiling if p.full_height else min(p.mantel_height, ceiling)
    wide = min(p.opening_width, p.width - 0.3) / 2
    lintel = min(p.opening_height, top - 0.2)
    hearth = 0.04 if p.hearth > 0 else 0.0
    front, back = p.depth, max(0.04, p.depth - 0.45)

    # The front has a hole. Its pieces share corners.
    levels = [0.0, lintel, top]
    for x0, x1, rows in ((-half, -wide, (0, 1)), (-wide, wide, (1,)), (wide, half, (0, 1))):
        for row in rows:
            z0, z1 = levels[row], levels[row + 1]
            mesh.face([(x0, front, z0), (x1, front, z0), (x1, front, z1), (x0, front, z1)],
                      (0, 1, 0), FIREPLACE)
    for x, sign in ((-half, -1), (half, 1)):
        mesh.face([(x, 0.0, 0.0), (x, front, 0.0), (x, front, lintel), (x, front, top),
                   (x, 0.0, top)], (sign, 0, 0), FIREPLACE)
    mesh.face([(-half, 0.0, top), (half, 0.0, top), (half, front, top), (-half, front, top)],
              UP, FIREPLACE)
    # The fire box gets narrower towards the back.
    deep = wide * 0.75
    corners = [(-wide, front), (-deep, back), (deep, back), (wide, front)]
    for a, b in zip(corners, corners[1:]):
        mesh.face([(*a, 0.0), (*b, 0.0), (*b, lintel), (*a, lintel)],
                  (b[1] - a[1], a[0] - b[0], 0.0), SOOT)
    mesh.face([(*c, 0.0) for c in corners], UP, SOOT)
    mesh.face([(*c, lintel) for c in corners], DOWN, SOOT)
    _logs(mesh, deep, (front + back) / 2)
    if hearth:
        block(mesh, rectangle((0.0, 0.0), (1.0, 0.0), -half - 0.05, half + 0.05, front,
                              front + p.hearth), 0.0, hearth, FIREPLACE, (False, True))
    shelf = min(p.mantel_height, ceiling)
    if p.mantel == "BEAM":
        block(mesh, rectangle((0.0, 0.0), (1.0, 0.0), -half - 0.06, half + 0.06, 0.0,
                              front + 0.16), shelf - 0.02, shelf + 0.1, FLOOR)
    elif p.mantel == "CLASSIC":
        post = min(0.16, (half - wide) * 0.8)
        lower = max(lintel + 0.05, shelf - 0.22)
        for s in (-1, 1):
            u0, u1 = sorted((s * half, s * (half - post)))
            block(mesh, rectangle((0.0, 0.0), (1.0, 0.0), u0, u1, front, front + 0.05), hearth,
                  lower, TRIM, (False, False))
        block(mesh, rectangle((0.0, 0.0), (1.0, 0.0), -half, half, front, front + 0.05), lower,
              shelf - 0.05, TRIM)
        for k, out in enumerate((0.09, 0.14)):
            block(mesh, rectangle((0.0, 0.0), (1.0, 0.0), -half - out + 0.05, half + out - 0.05,
                                  0.0, front + out), shelf - 0.05 + 0.03 * k,
                  shelf - 0.02 + 0.04 * k, TRIM)
    mesh.paint(choices(p))
    return mesh


def _logs(mesh, half, y):
    """Three logs, two below and one on top."""
    radius = 0.045
    for dy, z, share in ((-0.06, radius, 0.8), (0.06, radius, 0.8), (0.0, radius * 2.6, 0.65)):
        angles = [math.tau * k / 6 for k in range(6)]
        circle = [(y + dy + radius * math.cos(a), z + radius * math.sin(a)) for a in angles]
        slab(mesh, circle, (0.0, 0.0), (0.0, 1.0), half * 2 * share, FLOOR)


def chimney_outside(p: FireplaceParams, wall: float, ground: float, top: float) -> MeshData:
    """A chimney on the other side of a wall that is ``wall`` thick, from the ground up."""
    mesh = MeshData()
    lower = max(p.width, p.chimney_width)
    shoulder = 1.7
    d = (1.0, 0.0)
    back = -wall
    upright = rectangle((0.0, 0.0), d, -lower / 2, lower / 2, back - p.chimney_depth, back)
    narrow = p.chimney_width / 2
    slim = rectangle((0.0, 0.0), d, -narrow, narrow, back - p.chimney_depth, back)
    if lower - p.chimney_width < 0.05:
        block(mesh, slim, ground, top, CHIMNEY, (False, True))
    else:
        rise = shoulder + (lower - p.chimney_width) / 2 * 1.2
        block(mesh, upright, ground, shoulder, CHIMNEY, (False, False))
        frustum(mesh, upright, slim, shoulder, rise, CHIMNEY, (False, False))
        block(mesh, slim, rise, top, CHIMNEY, (False, True))
    _crown(mesh, p, back - p.chimney_depth / 2, top)
    mesh.paint(choices(p))
    return mesh


def chimney_inside(p: FireplaceParams, ceiling: float, top: float) -> MeshData:
    """The chimney above a room, through whatever is there."""
    mesh = MeshData()
    low = ceiling if p.full_height else min(p.mantel_height, ceiling)
    narrow = min(p.chimney_width, p.width) / 2
    depth = max(p.depth, 0.3)
    outline = rectangle((0.0, 0.0), (1.0, 0.0), -narrow, narrow, 0.0, depth)
    block(mesh, outline, low, top, CHIMNEY, (False, True))
    _crown(mesh, p, depth / 2, top)
    mesh.paint(choices(p))
    return mesh


def _crown(mesh, p: FireplaceParams, y: float, top: float):
    """The end of a chimney, around its middle at (0, y)."""
    depth = p.chimney_depth if y < 0 else max(p.depth, 0.3)
    width = p.chimney_width if y < 0 else min(p.chimney_width, p.width)

    def plate(out, low, high):
        block(mesh, rectangle((0.0, y), (1.0, 0.0), -width / 2 - out, width / 2 + out,
                              -depth / 2 - out, depth / 2 + out), low, high, CHIMNEY)

    if p.cap == "STEPPED":
        plate(0.025, top - 0.24, top - 0.16)
        plate(0.05, top - 0.16, top - 0.08)
        plate(0.075, top - 0.08, top)
    plate(0.09, top, top + 0.07)
    high = top + 0.07
    if not p.pots:
        inner = rectangle((0.0, y), (1.0, 0.0), -width * 0.25, width * 0.25, -depth * 0.2,
                          depth * 0.2)
        mesh.face([(*q, high + 0.002) for q in inner], UP, CHIMNEY)
        return
    count = p.pots
    radius = min(POT[0], width / count * 0.4, depth * 0.35)
    for k in range(count):
        x = (k - (count - 1) / 2) * width / count
        rings = [(ring((x, y), radius * r, 10), high + POT[1] * z)
                 for r, z in ((1.1, 0.0), (0.85, 0.75), (1.0, 0.85), (1.0, 1.0))]
        for (a, z0), (b, z1) in zip(rings, rings[1:]):
            frustum(mesh, a, b, z0, z1, CHIMNEY, (False, False))
        mesh.face([(*q, rings[-1][1]) for q in rings[-1][0]], UP, CHIMNEY)


def fireplace_boxes(p: FireplaceParams, ceiling: float):
    """Outlines with their bottom and top, for collision."""
    half = p.width / 2
    top = ceiling if p.full_height else min(p.mantel_height, ceiling)
    return [(rectangle((0.0, 0.0), (1.0, 0.0), -half, half, 0.0, p.depth), 0.0, top)]


def chimney_boxes(p: FireplaceParams, wall: float, ceiling: float, ground: float, top: float,
                  outside: bool):
    if outside:
        lower = max(p.width, p.chimney_width) / 2
        d = (1.0, 0.0)
        y0, y1 = -wall - p.chimney_depth, -wall
        narrow = p.chimney_width / 2
        return [(rectangle((0.0, 0.0), d, -lower, lower, y0, y1), ground, 1.7),
                (rectangle((0.0, 0.0), d, -narrow, narrow, y0, y1), 1.7, top)]
    narrow = min(p.chimney_width, p.width) / 2
    low = ceiling if p.full_height else min(p.mantel_height, ceiling)
    return [(rectangle((0.0, 0.0), (1.0, 0.0), -narrow, narrow, 0.0, max(p.depth, 0.3)), low, top)]
