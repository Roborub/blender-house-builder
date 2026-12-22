"""Turns a floor plan into walls, floors, ceilings, a roof and trim. No ``bpy``.

The floor is at z = 0, so the walls stand on the plane they were drawn on.
"""

from __future__ import annotations

import math
from dataclasses import replace

from .building_params import BuildingParams
from .materials import CEILING, FLOOR, PLASTER, ROOF, TRIM, WALL
from .meshdata import MeshData
from .openings import Placed, columns, holes_on, reveal, wall_side
from .plan import Layout, Loop, Plan, area
from .polygons import clip, convex_hull, convex_pieces, gable_edges, grow, mitres, roof_slopes, simplify

PARTS = ("Walls", "Floor", "Ceiling", "Roof", "Trim")
UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
MIN_COLLISION_THICKNESS = 0.1


def build_parts(layout: Layout, params: BuildingParams, placed: list[Placed] = ()
                ) -> dict[str, MeshData]:
    """One mesh per part. Parts with nothing in them are left out."""
    parts = {name: MeshData() for name in PARTS}
    base = -params.floor_thickness if params.floor else 0.0
    heights = _building_heights(layout)
    upper, kept = _without_low_walls(layout, heights)
    _walls(parts["Walls"], layout, base, placed, upper, kept)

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
        for loop in [room, *islands.get(id(room), [])]:
            _trims(parts["Trim"], layout, loop, params, height, placed)
    above = [replace(p, wall=kept.index(p.wall)) for p in placed if p.wall in kept]
    for loop in upper.loops:
        if not upper.is_inside(loop.sides[0]):
            continue
        height = heights[layout.loop_of[(kept[loop.sides[0][0]], 0)].component]
        if params.ceiling and loop in upper.rooms and not _is_nested(upper, loop):
            parts["Ceiling"].face([(*p, height) for p in simplify(loop.points)], DOWN, CEILING)
        _crown(parts["Trim"], upper, loop, params, height, above)
    if params.roof != "NONE":
        if layout.curves:  # Seen from further away, so it can do with fewer faces.
            plan = layout.source.copy()
            plan.curve_steps = max(2, plan.curve_steps // 2)
            layout = Layout(plan)
            heights = _building_heights(layout)
        _roofs(parts["Roof"], layout, params, heights)
    return {name: mesh for name, mesh in parts.items() if mesh.faces}


def build_collision(layout: Layout, params: BuildingParams, placed: list[Placed] = ()
                    ) -> dict[str, list[MeshData]]:
    """Convex pieces: walls with gaps for the doors, and as few as possible for each floor."""
    base = -params.floor_thickness if params.floor else 0.0
    walls = []
    for i in range(len(layout.plan.walls)):
        walls += _wall_collision(layout, i, base, placed)
    floors = []
    if params.floor:
        low = -max(params.floor_thickness, MIN_COLLISION_THICKNESS)
        for room in layout.rooms:
            if not _is_nested(layout, room):
                floors += [_prism(piece, low, 0.0) for piece in convex_pieces(room.points)]
    return {name: pieces for name, pieces in (("Walls", walls), ("Floor", floors)) if pieces}


def _wall_collision(layout: Layout, index: int, base: float, placed) -> list[MeshData]:
    wall = layout.plan.walls[index]
    rest = convex_hull(_footprint(layout, index))
    a, d = layout.start((index, 0)), layout.direction((index, 0))
    pieces = []
    for hole in holes_on(layout.plan, placed, (index, 0)):
        if not hole.door:
            continue
        p, q = ((a[0] + d[0] * u, a[1] + d[1] * u) for u in (hole.u0, hole.u1))
        back = (-d[0], -d[1])
        pieces.append(_prism(clip(rest, p, back), base, wall.height))
        rest = clip(rest, p, d)
        gap = clip(rest, q, back)
        pieces.append(_prism(gap, hole.z1, wall.height))
        if base < -1e-4:
            pieces.append(_prism(gap, base, 0.0))
        rest = clip(rest, q, d)
    return [*pieces, _prism(rest, base, wall.height)]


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


def _without_low_walls(layout: Layout, heights) -> tuple[Layout, list[int]]:
    """The layout up at the ceiling, where walls that end lower are not in the way.

    Also returns the original number of each wall in it.
    """
    kept = [
        i for i, w in enumerate(layout.plan.walls)
        if not (layout.is_inside((i, 0)) and layout.is_inside((i, 1)))
        or w.height > heights[layout.loop_of[(i, 0)].component] - 1e-4
    ]
    if len(kept) == len(layout.plan.walls):
        return layout, kept
    return Layout(Plan(layout.plan.points, [layout.plan.walls[i] for i in kept])), kept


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


def _fill_above(layout: Layout, side, upper: Layout, kept):
    """How the walls beside a low wall's end carry on above it: outline and top, or None."""
    before, after = layout.before[side], layout.after[side]
    walls = layout.plan.walls
    if side[0] in kept or before[0] not in kept or after[0] not in kept:
        return None
    if before == after or {before, side} & set(layout.gap_owner):
        return None
    low, high = kept.index(before[0]), kept.index(after[0])
    if upper.after[(low, before[1])] != (high, after[1]) or (low, before[1]) in upper.gap_owner:
        return None
    top = min(walls[before[0]].height, walls[after[0]].height)
    outline = [layout.right[side], upper.left[(low, before[1])], layout.left[side]]
    return (outline, top) if top > walls[side[0]].height + 1e-4 else None


def _walls(mesh: MeshData, layout: Layout, base: float, placed, upper: Layout, kept):
    walls = layout.plan.walls
    fills = {}
    for i in range(len(walls)):
        for side in ((i, 0), (i, 1)):
            fill = _fill_above(layout, side, upper, kept)
            if fill:
                fills[side] = fill
    # Heights where a neighbouring face starts or stops, for each corner.
    levels: dict[tuple[float, float], set[float]] = {}

    def key(p):
        return (round(p[0], 4), round(p[1], 4))

    def surface(side):
        """Maps metres along and up one side to a point on it."""
        a, d = layout.start(side), layout.direction(side)
        out = walls[side[0]].thickness / 2
        return lambda u, z: (a[0] + d[0] * u - d[1] * out, a[1] + d[1] * u + d[0] * out, z)

    upright = []
    pierced = []
    for side, (outline, top) in fills.items():
        d = layout.direction(side)
        for p, q in zip(outline, outline[1:]):
            if math.dist(p, q) < 1e-4:
                continue
            normal = (p[1] - q[1], q[0] - p[0], 0.0)
            if normal[0] * d[0] + normal[1] * d[1] < 0:
                normal = (-normal[0], -normal[1], 0.0)
            upright.append((p, q, walls[side[0]].height, top, normal, PLASTER))
    for i, wall in enumerate(walls):
        for side, back in (((i, 0), (i, 1)), ((i, 1), (i, 0))):
            inside = layout.is_inside(side)
            d = layout.direction(side)
            low = 0.0 if inside else base
            face = (layout.left[side], layout.right[back], low, wall.height,
                    (-d[1], d[0], 0.0), PLASTER if inside else WALL)
            holes = holes_on(layout.plan, placed, side)
            if holes:
                pierced.append((side, holes, face))
            else:
                upright.append(face)
            points = _end(layout, side)
            for k, ((p, cover), (q, _)) in enumerate(zip(points, points[1:])):
                low = walls[cover].height
                neighbour = layout.before[side] if k == 0 else layout.after[side]
                if neighbour in fills and cover == neighbour[0]:
                    low = fills[neighbour][1]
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
    for p, q, low, high, _, _ in [*upright, *(face for _, _, face in pierced)]:
        for corner in (p, q):
            levels.setdefault(key(corner), set()).update((low, high))
    unrolled = _unrolled(mesh, layout)
    for p, q, low, high, normal, material in upright:
        up = sorted(z for z in levels[key(q)] if low < z < high)
        down = sorted((z for z in levels[key(p)] if low < z < high), reverse=True)
        points = [(*p, low), (*q, low), *((*q, z) for z in up),
                  (*q, high), (*p, high), *((*p, z) for z in down)]
        island, start = unrolled.get((p, q), (None, None))
        mesh.face(points, normal, material, island, start)
    for side, holes, (p, q, low, high, normal, material) in pierced:
        a, d = layout.start(side), layout.direction(side)
        at = surface(side)
        ends = [(c[0] - a[0]) * d[0] + (c[1] - a[1]) * d[1] for c in (p, q)]
        wall_side(mesh, at, holes, ends, low, high, (levels[key(p)], levels[key(q)]), normal,
                  material)
        if side[1] == 0:
            other, length = surface((side[0], 1)), layout.plan.length(walls[side[0]])
            reveal(mesh, at, lambda u, z: other(length - u, z), holes, low, high, d)
    for i, wall in enumerate(walls):
        outline = _footprint(layout, i)
        for side in ((i, 0), (i, 1)):
            if side in fills:  # Stop where the walls beside it carry on.
                (right, corner, left), _ = fills[side]
                k = outline.index(layout.start(side))
                outline[k:k + 1] = [corner] if corner not in (right, left) else []
        for (index, end), holes, (p, q, *_) in pierced:
            if index == i:  # Match the corners along the top of the pierced side.
                k = next(k for k in range(len(outline)) if {outline[k - 1], outline[k]} == {p, q})
                at = surface((index, end))
                extra = [at(u, 0)[:2] for u in columns(holes)]
                outline[k:k] = sorted(extra, key=lambda c: math.dist(c, outline[k - 1]))
        mesh.face([(*p, wall.height) for p in outline], UP, PLASTER)
    for side, (outline, top) in fills.items():
        corners = [p for k, p in enumerate(outline) if math.dist(p, outline[k - 1]) > 1e-4]
        mesh.face([(*p, top) for p in [*corners, layout.start(side)]], UP, PLASTER)


def _unrolled(mesh: MeshData, layout: Layout):
    """The island and texture position of each face along a curve, by its two corners.

    The texture runs on from the straight wall before the curve.
    """
    result = {}
    for pieces in layout.curves.values():
        for end, order in ((0, pieces), (1, pieces[::-1])):
            island = mesh.new_island()
            first = layout.left[(order[0], end)]
            before = layout.direction((order[0], end))
            wall = next(i for i in range(layout.straight) for s in (0, 1)
                        if math.dist(layout.start((i, s)), layout.start((order[0], end))) < 1e-9)
            d = layout.direction((wall, 0))
            if d[0] * before[0] + d[1] * before[1] < 0:
                d = (-d[0], -d[1])
            # Textures run to the right as seen from the front, which is against the side.
            start = -(first[0] * d[0] + first[1] * d[1])
            for i in order:
                p, q = layout.left[(i, end)], layout.right[(i, 1 - end)]
                result[(p, q)] = (island, start)
                start -= math.dist(p, q)
    return result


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


def _roof_shape(outline, params: BuildingParams):
    """The roof's edge and its slopes. A flat roof has none."""
    for extra in (0.0, 0.004, 0.011, 0.023):  # A hair more can get past a tricky curve.
        reach = params.roof_overhang + extra
        edge = grow(outline, reach) if reach > 1e-4 else outline
        if params.roof == "FLAT":
            break
        try:
            return edge, roof_slopes(edge, gable_edges(edge) if params.roof == "GABLE" else set())
        except ValueError:
            continue
    return edge, None


def _roof(mesh: MeshData, outline, z: float, params: BuildingParams):
    """A closed roof, except above the rooms, where the ceiling hides it."""
    edge, slopes = _roof_shape(outline, params)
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
    if slopes is None:
        mesh.face([(*p, top) for p in edge], UP, ROOF)
        return
    gables = gable_edges(edge) if params.roof == "GABLE" else set()
    slope = math.tan(math.radians(params.roof_pitch))
    for i, corners in slopes:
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


def _trims(mesh: MeshData, layout: Layout, loop: Loop, params: BuildingParams, ceiling: float,
           placed):
    def sweep(profile, z, needed):
        heights = [z + h for _, h in profile]
        edges = _edges_beside(layout, loop, placed, min(heights), max(heights))
        _sweep(mesh, edges, profile, z, needed)

    base = params.base_size if params.base_trim != "NONE" else 0.0
    crown = params.crown_size if params.crown_trim != "NONE" else 0.0
    lowest = min(ceiling, *(e.height for e in loop.outline))
    if base and base < lowest:
        sweep(base_profile(params.base_trim, base), 0.0, base)
    if params.middle_trim != "NONE":
        z, half = params.middle_height, params.middle_size / 2
        if base < z - half and z + half < ceiling - crown:
            sweep(middle_profile(params.middle_trim, 2 * half), z, z + half)


def _crown(mesh: MeshData, layout: Layout, loop: Loop, params: BuildingParams, ceiling: float,
           placed):
    if params.crown_trim == "NONE":
        return
    base = params.base_size if params.base_trim != "NONE" else 0.0
    if base + params.crown_size < ceiling:
        profile = crown_profile(params.crown_trim, params.crown_size)
        edges = _edges_beside(layout, loop, placed, ceiling - params.crown_size, ceiling)
        _sweep(mesh, edges, profile, ceiling, ceiling)


def _edges_beside(layout: Layout, loop: Loop, placed, low: float, high: float):
    """The start, height and use of each piece of a room's outline.

    Pieces behind a door or window that reaches between ``low`` and ``high`` get no trim.
    """
    edges = []
    for e, after in zip(loop.outline, loop.outline[1:] + loop.outline[:1]):
        if math.dist(e.start, after.start) <= 1e-4:
            continue
        edges.append((e.start, e.height, True))
        if e.side is None:
            continue
        a, d = layout.start(e.side), layout.direction(e.side)
        first = (e.start[0] - a[0]) * d[0] + (e.start[1] - a[1]) * d[1]
        length = layout.plan.length(layout.plan.walls[e.side[0]])
        gaps = []
        for p in placed:
            side, below, above = p.cover()
            if p.wall != e.side[0] or p.problem:
                continue
            if p.z0 - below < high - 1e-4 and p.z1 + above > low + 1e-4:
                u0, u1 = p.extent(e.side[1], length)
                gaps.append((u0 - side, u1 + side))
        joined = []
        for u0, u1 in sorted(gaps):
            if joined and u0 < joined[-1][1] + 1e-3:
                joined[-1][1] = max(u1, joined[-1][1])
            else:
                joined.append([u0, u1])

        def at(u):
            return (e.start[0] + d[0] * (u - first), e.start[1] + d[1] * (u - first))

        for u0, u1 in joined:
            if u0 - first > 1e-3:
                edges.append((at(u0), e.height, False))
            else:
                edges[-1] = (e.start, e.height, False)
            if math.dist(at(u1), after.start) > 1e-3:
                edges.append((at(u1), e.height, True))
    return edges


def _sweep(mesh: MeshData, edges, profile, z: float, needed: float):
    """Run a profile along the walls that are at least ``needed`` high."""
    points = [start for start, _, _ in edges]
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
        return edges[i][2] and edges[i][1] >= needed - 1e-4 and along > 1e-6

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
