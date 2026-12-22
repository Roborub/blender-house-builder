"""Turns a floor plan into walls, floors, ceilings, a roof and trim. No ``bpy``.

The floor is at z = 0, so the walls stand on the plane they were drawn on.
"""

from __future__ import annotations

import math

from .building_params import BuildingParams
from .geometry import ROOF, TRIM, WALL
from .meshdata import MeshData
from .plan import Layout, Loop, Plan, area
from .polygons import convex_hull, convex_pieces, gable_edges, grow, mitres, roof_slopes, simplify

PLASTER, FLOOR, CEILING = "Plaster", "Floor", "Ceiling"
PARTS = ("Walls", "Floor", "Ceiling", "Roof", "Trim")
UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
MIN_COLLISION_THICKNESS = 0.1


def build_parts(plan: Plan, params: BuildingParams) -> dict[str, MeshData]:
    """One mesh per part. Parts with nothing in them are left out."""
    layout = Layout(plan)
    parts = {name: MeshData() for name in PARTS}
    base = -params.floor_thickness if params.floor else 0.0
    _walls(parts["Walls"], layout, base)

    heights = _building_heights(layout)
    islands: dict[int, list[Loop]] = {}
    for loop in layout.outsides:
        room = layout.enclosing_room(loop)
        if room:
            islands.setdefault(id(room), []).append(loop)
    for room in layout.rooms:
        height = heights[room.component]
        # A room standing free inside another one shares its floor and ceiling.
        if not _is_nested(layout, room):
            corners = simplify(room.points)
            if params.floor:
                parts["Floor"].face([(*p, 0.0) for p in corners], UP, FLOOR)
            if params.ceiling:
                parts["Ceiling"].face([(*p, height) for p in corners], DOWN, CEILING)
        for loop in [room, *islands.get(id(room), [])]:
            _trims(parts["Trim"], loop, params, height)
    if params.roof != "NONE":
        _roofs(parts["Roof"], layout, params, heights)
    return {name: mesh for name, mesh in parts.items() if mesh.faces}


def build_collision(plan: Plan, params: BuildingParams) -> dict[str, list[MeshData]]:
    """Convex pieces: one for each wall, and as few as possible for each floor."""
    layout = Layout(plan)
    base = -params.floor_thickness if params.floor else 0.0
    walls = [
        _prism(convex_hull(_footprint(layout, i)), base, w.height)
        for i, w in enumerate(plan.walls)
    ]
    floors = []
    if params.floor:
        low = -max(params.floor_thickness, MIN_COLLISION_THICKNESS)
        for room in layout.rooms:
            if not _is_nested(layout, room):
                floors += [_prism(piece, low, 0.0) for piece in convex_pieces(room.points)]
    return {name: pieces for name, pieces in (("Walls", walls), ("Floor", floors)) if pieces}


def _is_nested(layout: Layout, room: Loop) -> bool:
    return layout.enclosing_room(room) is not None


def _building_heights(layout: Layout) -> dict[int, float]:
    """The ceiling of connected rooms is level, on top of their tallest wall."""
    heights: dict[int, float] = {}
    for loop in layout.loops:
        heights[loop.component] = max(heights.get(loop.component, 0.0), loop.height)
    nested = {r.component: layout.enclosing_room(r) for r in layout.rooms}
    for component, around in nested.items():
        while around:
            heights[component] = heights[around.component]
            around = layout.enclosing_room(around)
    return heights


# Walls


def _end(layout: Layout, side):
    """A wall's end, from its right corner to its left, as seen looking along it.

    Each point comes with the wall that the piece up to the next point leans on.
    The wall's own index means that nothing covers the piece.
    """
    left, right = layout.left[side], layout.right[side]
    after, before = layout.after[side], layout.before[side]
    if after == side:
        return [(right, side[0]), (left, None)]
    points = [(right, before[0])]
    if layout.gap_owner.get(before) == side:
        points = [(right, side[0]), (layout.left[before], before[0])]
    points.append((layout.start(side), after[0]))
    if layout.gap_owner.get(side) == side:
        points.append((layout.right[after], side[0]))
    points.append((left, None))
    return points


def _footprint(layout: Layout, index: int):
    """A wall seen from above, counter-clockwise."""
    points = []
    for side in ((index, 0), (index, 1)):
        points += [p for p, _ in _end(layout, side)][::-1]
    return points[::-1]


def _walls(mesh: MeshData, layout: Layout, base: float):
    walls = layout.plan.walls
    # Heights where a neighbouring face starts or stops, for each corner.
    levels: dict[tuple[float, float], set[float]] = {}

    def key(p):
        return (round(p[0], 4), round(p[1], 4))

    upright = []
    for i, wall in enumerate(walls):
        for side, back in (((i, 0), (i, 1)), ((i, 1), (i, 0))):
            inside = layout.is_inside(side)
            d = layout.direction(side)
            low = 0.0 if inside else base
            upright.append((layout.left[side], layout.right[back], low, wall.height,
                            (-d[1], d[0], 0.0), PLASTER if inside else WALL))
            points = _end(layout, side)
            for k, ((p, cover), (q, _)) in enumerate(zip(points, points[1:])):
                low = walls[cover].height
                if cover == i:
                    # Bare from the floor up. The space beside it decides the finish.
                    inside = layout.is_inside(layout.before[side] if k == 0 else side)
                    low = 0.0 if inside else base
                if wall.height - low < 1e-4 or math.dist(p, q) < 1e-4:
                    continue
                normal = (p[1] - q[1], q[0] - p[0], 0.0)
                if normal[0] * d[0] + normal[1] * d[1] > 0:
                    normal = (-normal[0], -normal[1], 0.0)
                upright.append((p, q, low, wall.height, normal, PLASTER if inside else WALL))
    for p, q, low, high, _, _ in upright:
        for corner in (p, q):
            levels.setdefault(key(corner), set()).update((low, high))
    for p, q, low, high, normal, material in upright:
        up = sorted(z for z in levels[key(q)] if low < z < high)
        down = sorted((z for z in levels[key(p)] if low < z < high), reverse=True)
        points = [(*p, low), (*q, low), *((*q, z) for z in up),
                  (*q, high), (*p, high), *((*p, z) for z in down)]
        mesh.face(points, normal, material)
    for i, wall in enumerate(walls):
        mesh.face([(*p, wall.height) for p in _footprint(layout, i)], UP, PLASTER)


# Roof


def _roofs(mesh: MeshData, layout: Layout, params: BuildingParams, heights):
    solid = layout.without_loose_walls()
    for loop in solid.outsides:
        # Loose walls can link buildings, so look up the height through a wall they share.
        middle = loop.centre[0]
        component = next(l.component for l in layout.loops if middle in l.centre)
        outside = next(l for l in layout.outsides if l.component == component)
        if layout.enclosing_room(outside) or solid.enclosing_room(loop):
            continue
        _roof(mesh, simplify(loop.points[::-1]), heights[component], params)


def _roof(mesh: MeshData, outline, z: float, params: BuildingParams):
    """A closed roof, except above the rooms, where the ceiling hides it."""
    edge = grow(outline, params.roof_overhang) if params.roof_overhang > 1e-4 else outline
    top = z + params.roof_thickness
    n = len(edge)
    rim = mesh.new_island()
    for i in range(n):
        j = (i + 1) % n
        a, b = edge[i], edge[j]
        outward = (b[1] - a[1], a[0] - b[0], 0.0)
        mesh.face([(*a, z), (*b, z), (*b, top), (*a, top)], outward, TRIM)
        if edge is not outline:
            mesh.face([(*a, z), (*b, z), (*outline[j], z), (*outline[i], z)], DOWN, TRIM, rim)
    if params.roof == "FLAT":
        mesh.face([(*p, top) for p in edge], UP, ROOF)
        return
    gables = gable_edges(edge) if params.roof == "GABLE" else set()
    slope = math.tan(math.radians(params.roof_pitch))
    for i, corners in roof_slopes(edge, gables):
        a, b = edge[i], edge[(i + 1) % n]
        outward = (b[1] - a[1], a[0] - b[0], 0.0) if i in gables else UP
        points = [(x, y, top + h * slope) for x, y, h in corners]
        mesh.face(points, outward, WALL if i in gables else ROOF)


# Trim. A profile is a list of (distance from the wall, height) points, from the top
# down. It starts and ends on the wall, floor or ceiling, so its back stays open.


def _arc(centre, radius, start, end, steps):
    angles = [math.radians(start + (end - start) * i / steps) for i in range(steps + 1)]
    return [(centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a)) for a in angles]


def base_profile(kind: str, size: float):
    if kind == "QUARTER_ROUND":
        return _arc((0, 0), size, 90, 0, 4)
    depth = min(0.018, size * 0.4)
    board = [(0, size), (depth / 2, size), (depth, size * 0.9)]
    if kind == "BASEBOARD":
        return [*board, (depth, 0)]
    return board + _arc((depth, 0), min(0.02, size * 0.4), 90, 0, 4)


def middle_profile(kind: str, size: float):
    if kind == "HALF_ROUND":
        return _arc((0, 0), size / 2, 90, -90, 8)
    shape = ((0, 0.5), (0.3, 0.45), (0.4, 0.3), (0.3, 0.15), (0.22, -0.2), (0.12, -0.45), (0, -0.5))
    return [(d * size, z * size) for d, z in shape]


def crown_profile(kind: str, size: float):
    if kind == "COVE":
        return _arc((size, -size), size, 90, 180, 5)
    steps = 8
    curve = []
    for i in range(steps + 1):
        t = 1 - i / steps
        curve.append((0.12 + 0.68 * t, -0.88 + 0.74 * (t - 0.13 * math.sin(math.tau * t))))
    shape = [(0.9, 0), (0.9, -0.14), *curve, (0.12, -1), (0, -1)]
    return [(d * size, z * size) for d, z in shape]


def _trims(mesh: MeshData, loop: Loop, params: BuildingParams, ceiling: float):
    base = params.base_size if params.base_trim != "NONE" else 0.0
    crown = params.crown_size if params.crown_trim != "NONE" else 0.0
    lowest = min(ceiling, *(e.height for e in loop.outline))
    if base and base < lowest:
        _sweep(mesh, loop, base_profile(params.base_trim, base), 0.0, base)
    if params.middle_trim != "NONE":
        z, half = params.middle_height, params.middle_size / 2
        if base < z - half and z + half < ceiling - crown:
            _sweep(mesh, loop, middle_profile(params.middle_trim, 2 * half), z, z + half)
    if crown and base + crown < ceiling:
        _sweep(mesh, loop, crown_profile(params.crown_trim, crown), ceiling, ceiling)


def _sweep(mesh: MeshData, loop: Loop, profile, z: float, needed: float):
    """Run a profile along the walls that are at least ``needed`` high."""
    edges = [
        e for e, after in zip(loop.outline, loop.outline[1:] + loop.outline[:1])
        if math.dist(e.start, after.start) > 1e-4
    ]
    points = [e.start for e in edges]
    corners = mitres(points)
    n = len(points)

    def at(i, d, height):
        return (points[i][0] + corners[i][0] * d, points[i][1] + corners[i][1] * d, z + height)

    deepest = max(d for d, _ in profile)

    def fits(i):
        """The wall is high enough, and long enough for the corners at both ends."""
        a, b = points[i], points[(i + 1) % n]
        p, q = at(i, deepest, 0), at((i + 1) % n, deepest, 0)
        along = (q[0] - p[0]) * (b[0] - a[0]) + (q[1] - p[1]) * (b[1] - a[1])
        return edges[i].height >= needed - 1e-4 and along > 1e-6

    used = [fits(i) for i in range(n)]
    for i in range(n):
        if not used[i]:
            continue
        j = (i + 1) % n
        a, b = points[i], points[j]
        length = math.dist(a, b)
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        for (d0, z0), (d1, z1) in zip(profile, profile[1:]):
            out, up = z0 - z1, d1 - d0
            face = [at(i, d0, z0), at(j, d0, z0), at(j, d1, z1), at(i, d1, z1)]
            mesh.face(face, (-d[1] * out, d[0] * out, up), TRIM)
        on_wall = max(profile[0][0], profile[-1][0]) < 1e-9
        outline = profile if on_wall else [*profile, (0, 0)]
        if not used[i - 1]:
            mesh.face([at(i, *p) for p in outline], (-d[0], -d[1], 0.0), TRIM)
        if not used[j]:
            mesh.face([at(j, *p) for p in outline], (d[0], d[1], 0.0), TRIM)


def _prism(outline, low: float, high: float) -> MeshData:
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
