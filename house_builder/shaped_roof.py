"""The roof on top of a sheet that was shaped by hand, and the walls up to it. No ``bpy``."""

from __future__ import annotations

import math

from .attic import cut_face, cut_slope
from .building_params import BuildingParams
from .eaves import RoofEdge
from .materials import ROOF, TRIM, WALL, choice
from .meshdata import MeshData
from .plan import Layout, segment_position
from .polygons import clip, convex_hull, simplify
from .regions import combine, pieces, spread
from .shape import SAME, Sheet, extended, reach_of, sheets_of
from .solids import DOWN, UP


def add_shaped(mesh: MeshData, layout: Layout, walls: Layout, styles, above, outer: str, tall,
               openings, tops: bool = True) -> list[RoofEdge]:
    """Build the roofs of all sheets, or without ``tops`` only the walls below them. ``walls`` is the layout with the curves of the walls.

    The rooms without a roof stay open. Returns what other parts need to know: the upright
    faces above the walls, the slopes, and the level edges for eaves and gutters.
    """
    result = []
    flat = sheets_of(layout.source)
    for number, sheet in enumerate(layout.sheets):
        rooms = [(r, s) for r, s in zip(layout.rooms, styles) if layout.sheet_over(r) is sheet]
        covered = [s for _, s in rooms if s.roof != "NONE"]
        faces = _fronts(mesh, walls, walls.sheets[number], outer, tall)
        result.append(faces)
        if not covered or not tops:
            continue
        style = max(covered, key=covered.count)
        bare = [r.centre for r, s in rooms if s.roof == "NONE"]
        wide = extended(flat[number], reach_of(layout.source, style.roof_overhang))
        result += _top(mesh, layout, number, wide, style, above, bare, openings)
    return result


def _outline(layout: Layout, sheet: Sheet):
    """The middle of the outside walls with its curves, and half the width of each wall."""
    rooms = [r.centre for r in layout.rooms if layout.sheet_over(r) is sheet]
    shape = combine([rooms], lambda u: u[0] is not None or None)[True][0]
    lines = [(*layout.plan.ends(w), w.thickness / 2) for w in layout.plan.walls]
    half = []
    for p, q in zip(shape.points, shape.points[1:] + shape.points[:1]):
        middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        half.append(-min((round(segment_position(middle, a, b)[1], 3), -size)
                         for a, b, size in lines if math.dist(a, b) > 1e-6
                         and -1e-3 < segment_position(middle, a, b)[0] < math.dist(a, b) + 1e-3)[1])
    return shape.points, half


def _fronts(mesh: MeshData, layout: Layout, sheet: Sheet, outer: str, tall) -> RoofEdge:
    points, half = _outline(layout, sheet)
    outline, numbers = spread(points, half)
    low = min(w.height for w in layout.plan.walls
              if layout.is_inside((layout.plan.walls.index(w), 0))
              != layout.is_inside((layout.plan.walls.index(w), 1)))
    faces = []
    n = len(outline)
    for k in range(n):
        a, b = outline[k], outline[(k + 1) % n]
        length = math.dist(a, b)
        if length < 1e-4:
            continue
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        tops = [(u, z - low) for u, z in sheet.profile(a, b)]
        if not tops or max(h for _, h in tops) < SAME:
            continue
        flat = simplify([(0.0, 0.0), (length, 0.0), *((u, max(0.0, h)) for u, h in tops[::-1])])
        corners = [(a[0] + d[0] * u, a[1] + d[1] * u, h) for u, h in flat]
        faces.append((k, corners))
        cut_face(mesh, [(x, y, low + h) for x, y, h in corners], (d[1], -d[0], 0.0), outer, tall)
    gables = {k for k, _ in faces}
    return RoofEdge(outline, outline, [i is not None for i in numbers], gables, low, low, faces,
                    1.0, rakes={k: 0.0 for k in gables}, pitches=[90.0] * n, shaped=True)


def _top(mesh: MeshData, layout: Layout, number: int, sheet: Sheet, style: BuildingParams, above,
         bare, openings) -> list[RoofEdge]:
    points, half = _outline(layout, layout.sheets[number])
    outline, edge, numbers = spread(points, half, [h + style.roof_overhang for h in half])
    material, thick = choice(ROOF, style.roof_material), style.roof_thickness
    patches = [outline for outline, _ in sheet.patches]
    blocked = [*above, *bare]

    def piece(under):
        inside, patch, other = under
        if inside is None or patch is None or other is not None:
            return None
        return sheet.patches[patch][1]

    slopes = []
    rim = mesh.new_island()
    for plane, shapes in combine([[edge], patches, blocked], piece).items():
        for shape in shapes:
            for part in pieces(shape):
                corners = [(*p, sheet.level(plane, p)) for p in part]
                cut_slope(mesh, [(x, y, z + thick) for x, y, z in corners], material, openings)
                slopes.append((_foot(outline, sheet.planes[plane], part), corners))
            for loop in (shape, *shape.holes):
                for i, beside in enumerate(loop.beside):
                    if beside[0] is not None and (beside[2] is None or beside[2] < len(above)):
                        continue  # More roof, or the wall of the storey above.
                    a, b = loop.points[i], loop.points[(i + 1) % len(loop.points)]
                    za, zb = sheet.level(plane, a), sheet.level(plane, b)
                    mesh.face([(*a, za), (*b, zb), (*b, zb + thick), (*a, za + thick)],
                              (b[1] - a[1], a[0] - b[0], 0.0), TRIM, rim)

    def under(where):
        inside, wall, patch, other = where
        return piece((inside, patch, other)) if wall is None else None

    for plane, shapes in combine([[edge], [outline], patches, blocked], under).items():
        for shape in shapes:
            for part in pieces(shape):
                mesh.face([(*p, sheet.level(plane, p)) for p in part], DOWN, TRIM)

    n = len(edge)
    main = RoofEdge(outline, edge, [False] * n, set(), 0.0, thick, slopes, 1.0, material,
                    pitches=[0.0] * n, shaped=True)
    levels: dict[tuple[float, float], set[int]] = {}
    for k, i in enumerate(numbers):
        ends = [line[j] for line in (outline, edge) for j in (k, (k + 1) % n)]
        if i is None or not style.roof_overhang or math.dist(*ends[:2]) < 1e-3:
            continue
        wall, rand = sheet.profile(*ends[:2]), sheet.profile(*ends[2:])
        if wall and rand and all(max(z for _, z in line) - min(z for _, z in line) < 5e-3
                                 for line in (wall, rand)):
            levels.setdefault((round(wall[0][1], 3), round(rand[0][1], 3)), set()).add(k)
    return [main] + [
        RoofEdge(outline, edge, [k in found for k in range(n)], set(), high, end + thick, [], 0.0,
                 material, pitches=[0.0] * n, shaped=True, drop=high - end)
        for (high, end), found in levels.items()]


def _foot(outline, plane, part) -> int:
    """The edge of the house that a slope comes down to, or else the one it leans to most."""
    _, x, y = plane
    middle = [sum(c) / len(part) for c in zip(*part)]
    best = (-math.inf, 0)
    for k, a in enumerate(outline):
        b = outline[(k + 1) % len(outline)]
        length = math.dist(a, b)
        if length > 0.1:
            out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
            away = (a[0] - middle[0]) * out[0] + (a[1] - middle[1]) * out[1]
            facing = -(x * out[0] + y * out[1]) / max(math.hypot(x, y), 1e-9)
            best = max(best, (round(facing, 3), -away, k)[::2] if away > 0 else best)
    return best[1]


def raised_collision(layout: Layout, index: int, rest, base: float, doors) -> list[MeshData]:
    """Convex pieces of a wall that goes up to its sheet, or nothing if it has none."""
    wall = layout.plan.walls[index]
    side = next((s for s in ((index, 0), (index, 1)) if layout.is_inside(s)), None)
    sheet = side and layout.sheet_over(layout.loop_of[side])
    tops = sheet and sheet.profile(*layout.plan.ends(wall))
    if not tops:
        return []
    a, d = layout.start((index, 0)), layout.direction((index, 0))

    def at(u):
        return (a[0] + d[0] * u, a[1] + d[1] * u)

    def high(u):
        for (u0, z0), (u1, z1) in zip(tops, tops[1:]):
            if u <= u1 and u1 - u0 > 1e-6 or (u1, z1) == tops[-1]:
                return z0 + (z1 - z0) * (u - u0) / max(u1 - u0, 1e-6)

    stops = sorted({u for u, _ in tops[1:-1]} | {u for h in doors for u in (h.u0, h.u1)})
    result = []
    for start, end in zip([None, *stops], [*stops, None]):
        part = convex_hull(rest)
        if start is not None:
            part = clip(part, at(start), d)
        if end is not None and part:
            part = clip(part, at(end), (-d[0], -d[1]))
        if len(part) < 3:
            continue
        us = [(p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1] for p in part]
        middle = (min(us) + max(us)) / 2
        door = next((h for h in doors if h.u0 < middle < h.u1), None)
        if door:
            result.append(_block(part, us, lambda u, z=door.z1: z, high))
            if base < -1e-4:
                result.append(_block(part, us, lambda u: base, lambda u: 0.0))
        else:
            result.append(_block(part, us, lambda u: base, high))
    return result


def _block(outline, us, low, high) -> MeshData:
    mesh = MeshData()
    lower = [(*p, low(u)) for p, u in zip(outline, us)]
    upper = [(*p, max(low(u) + 0.01, high(u))) for p, u in zip(outline, us)]
    mesh.face(lower, DOWN, WALL)
    mesh.face(upper, UP, WALL)
    n = len(outline)
    for i in range(n):
        j = (i + 1) % n
        a, b = outline[i], outline[j]
        mesh.face([lower[i], lower[j], upper[j], upper[i]], (b[1] - a[1], a[0] - b[0], 0.0), WALL)
    return mesh
