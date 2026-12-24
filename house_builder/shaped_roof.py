"""The roof on top of a sheet that was shaped by hand, and the walls up to it. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .attic import cut_face, cut_slope
from .building_params import BuildingParams
from .eaves import RoofEdge
from .lids import top_of
from .materials import ROOF, TRIM, WALL, choice
from .meshdata import MeshData
from .plan import Layout, Point, lerp, segment_position
from .polygons import clip, convex_hull, simplify
from .regions import combine, pieces, spread
from .shape import SAME, Sheet, extended, reach_of, shared, sheets_of
from .solids import DOWN, UP


def add_shaped(mesh: MeshData, layout: Layout, walls: Layout, styles, above, outer: str, tall,
               openings, tops: bool = True) -> list[RoofEdge]:
    """Build the roofs of all sheets, or without ``tops`` only the walls below them. ``walls`` is
    the layout with the curves of the walls.

    The rooms without a roof stay open. Returns what other parts need to know: the upright
    faces above the walls, the slopes, and the level edges for eaves and gutters.
    """
    result = []
    plates: list[Plate] = []
    flat = sheets_of(layout.source)
    for number, sheet in enumerate(layout.sheets):
        rooms = [(r, s) for r, s in zip(layout.rooms, styles) if layout.sheet_over(r) is sheet]
        covered = [s for _, s in rooms if s.roof != "NONE"]
        for border in _borders(walls, walls.sheets[number]):
            result.append(_fronts(mesh, walls, walls.sheets[number], border, outer, tall))
        if not covered or not tops:
            continue
        style = max(covered, key=covered.count)
        bare = [simplify(r.points) for r, s in rooms if s.roof == "NONE"]  # Not the walls.
        wide = extended(flat[number], reach_of(layout.source, style.roof_overhang))
        plates.append(_plate(layout, layout.sheets[number], wide, style, bare))
    for plate in plates:
        blocked = [part for other in plates if other is not plate
                   for part in _clash(plate, other, plates.index(other) < plates.index(plate))]
        result += _top(mesh, plate, above, [*plate.bare, *blocked], openings)
    return result


@dataclass
class Border:
    """The middle of the walls around a roof, with half the width of each wall."""

    points: list[Point]
    half: list[float]
    beside: list  # The other roof at each wall.
    higher: list[int]  # Whether this roof is above that one, 1, below it, -1, or level with it.


def _borders(layout: Layout, sheet: Sheet) -> list[Border]:
    """The outside of a roof, and what is around other roofs in the middle of it."""
    rooms = [r.centre for r in layout.rooms if layout.sheet_over(r) is sheet]
    if not rooms:
        return []
    shape = combine([rooms], lambda u: u[0] is not None or None)[True][0]
    lines = [(*layout.plan.ends(w), w.thickness / 2) for w in layout.plan.walls]
    result = []
    for loop in (shape, *shape.holes):
        border = Border([], [], [], [])
        for p, q in zip(loop.points, loop.points[1:] + loop.points[:1]):
            middle = lerp(p, q, 0.5)
            half = -min((round(segment_position(middle, a, b)[1], 3), -size)
                        for a, b, size in lines if math.dist(a, b) > 1e-6
                        and -1e-3 < segment_position(middle, a, b)[0] < math.dist(a, b) + 1e-3)[1]
            for share, other, higher in _neighbours(layout, sheet, p, q):
                border.points.append(lerp(p, q, share))
                border.half.append(half)
                border.beside.append(other)
                border.higher.append(higher)
        result.append(border)
    return result


def _neighbours(layout: Layout, sheet: Sheet, p: Point, q: Point):
    """Where other roofs start and stop along a wall, or go above or below this one."""
    length = math.dist(p, q)
    found = []
    for other in layout.sheets if len(layout.sheets) > 1 else ():
        for ring in other.rings if other is not sheet else ():
            for i, j in zip(ring, ring[1:] + ring[:1]):
                part = shared(p, q, other.points[i][:2], other.points[j][:2])
                if part:
                    found.append((*part, other))
    stops = {0.0}
    for start, end, other in found:
        stops |= {start, end}
        gaps = difference(sheet, other, p, q)
        for (u, one, two), (v, three, four) in zip(gaps, gaps[1:]):
            before, after = one - two, three - four
            if before * after < 0 and min(abs(before), abs(after)) > SAME:
                stops.add(u + (v - u) * before / (before - after))
    ordered = []
    for u in sorted(stops):
        if u < length - 0.01 and (not ordered or u - ordered[-1] > 0.01):
            ordered.append(u)
    for u, v in zip(ordered, [*ordered[1:], length]):
        middle = lerp(p, q, (u + v) / 2 / length)
        other = next((o for start, end, o in found if start < (u + v) / 2 < end), None)
        gap = 0.0 if other is None else (sheet.height(middle) or 0.0) - (other.height(middle) or 0.0)
        yield u / length, other, 0 if abs(gap) < 5 * SAME else 1 if gap > 0 else -1


def difference(one: Sheet, other: Sheet, a: Point, b: Point):
    """The heights of two sheets wherever one of them bends along a line."""
    lines = one.profile(a, b), other.profile(a, b)
    if not all(lines):
        return []
    stops = sorted({round(u, 5) for line in lines for u, _ in line})
    return [(u, *(at_metre(line, u) for line in lines)) for u in stops]


def at_metre(profile, u: float) -> float:
    """The height of a profile somewhere along it."""
    for (u0, z0), (u1, z1) in zip(profile, profile[1:]):
        if u <= u1 and u1 - u0 > 1e-6:
            return z0 + (z1 - z0) * (max(u, u0) - u0) / (u1 - u0)
    return profile[-1][1]


def highest(layout: Layout, wall: int) -> list[tuple[float, float]]:
    """How high a wall goes, up to the higher one of the roofs beside it."""
    ends, sheets = layout.plan.ends(layout.plan.walls[wall]), _beside(layout, wall)
    if len(sheets) < 2:
        return sheets[0].profile(*ends) if sheets else []
    return [(u, max(one, two)) for u, one, two in difference(*sheets, *ends)]


def lowest(layout: Layout, wall: int) -> list[tuple[float, float]]:
    """The lower one of two roofs beside a wall, if there are two."""
    sheets = _beside(layout, wall)
    return [(u, min(one, two)) for u, one, two in difference(
        *sheets, *layout.plan.ends(layout.plan.walls[wall]))] if len(sheets) > 1 else []


def _beside(layout: Layout, wall: int) -> list[Sheet]:
    sheets: list[Sheet] = []
    for side in ((wall, 0), (wall, 1)):
        sheet = layout.sheet_over(layout.loop_of[side]) if layout.is_inside(side) else None
        if sheet and sheet not in sheets:
            sheets.append(sheet)
    return sheets


def _fronts(mesh: MeshData, layout: Layout, sheet: Sheet, border: Border, outer: str,
            tall) -> RoofEdge:
    """The outside of the walls above the lowest spot of the roofs, or above a lower roof."""
    reach = [half * higher if other else half for half, other, higher in zip(
        border.half, border.beside, border.higher)]
    outline, numbers = spread(border.points, reach)
    low = min(w.height for i, w in enumerate(layout.plan.walls)
              if layout.is_inside((i, 0)) != layout.is_inside((i, 1)))
    faces = []
    n = len(outline)
    for k in range(n):
        a, b = outline[k], outline[(k + 1) % n]
        length = math.dist(a, b)
        i = numbers[k]
        if length < 1e-4:
            continue
        if i is None:
            i = numbers[(k + 1) % n]
            if border.beside[i] or border.beside[i - 1]:
                continue  # Inside of the walls of the other roof.
        other = border.beside[i]
        if other and border.higher[i] < 1:
            continue
        d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        if other:
            gaps = [(u, z - low, max(0.0, y - low)) for u, z, y in difference(sheet, other, a, b)]
            foot = [(u, min(y, max(0.0, z))) for u, z, y in gaps]
            tops = [(u, z) for u, z, _ in gaps]
        else:
            foot = [(0.0, 0.0), (length, 0.0)]
            tops = _with_zeros([(u, z - low) for u, z in sheet.profile(a, b)])
        if not tops or max(h - at_metre(foot, u) for u, h in tops) < SAME:
            continue
        flat = simplify([*foot, *((u, max(0.0, h)) for u, h in tops[::-1])])
        if len(flat) < 3:
            continue
        corners = [(a[0] + d[0] * u, a[1] + d[1] * u, h) for u, h in flat]
        faces.append((k, corners))
        cut_face(mesh, [(x, y, low + h) for x, y, h in corners], (d[1], -d[0], 0.0), outer, tall)
    gables = {k for k, _ in faces}
    return RoofEdge(outline, outline, [i is not None for i in numbers], gables, low, low, faces,
                    1.0, rakes={k: 0.0 for k in gables}, pitches=[90.0] * n, shaped=True)


def _with_zeros(line) -> list[tuple[float, float]]:
    """The same heights with a point wherever they go through zero."""
    result = line[:1]
    for (u0, z0), (u1, z1) in zip(line, line[1:]):
        if z0 * z1 < 0:
            result.append((u0 + (u1 - u0) * z0 / (z0 - z1), 0.0))
        result.append((u1, z1))
    return result


def _overhang(sheet: Sheet, border: Border, i: int, style: BuildingParams) -> float:
    """How far a roof goes past the middle of the walls on one side."""
    half, other = border.half[i], border.beside[i]
    if other is None:
        return half + style.roof_overhang
    if border.higher[i] < 1:
        return half * border.higher[i]
    p, q = border.points[i], border.points[(i + 1) % len(border.points)]
    length = math.dist(p, q)
    out = ((q[1] - p[1]) / length, (p[0] - q[0]) / length)
    for more in (half, half + style.roof_overhang):  # It must not hang down into the other one.
        a, b = ((r[0] + out[0] * more, r[1] + out[1] * more) for r in (p, q))
        gaps = difference(sheet, other, a, b)
        if not gaps or min(z - y for _, z, y in gaps) < style.roof_thickness + 0.02:
            return half
    return half + style.roof_overhang


@dataclass
class Plate:
    """The flat outlines of a roof, before it gets its heights."""

    outline: list[Point]  # The outside of the walls.
    edge: list[Point]
    free: list[bool]  # Which pieces of the edge hang over the open air.
    hidden: list[tuple[Point, Point]]  # Edges against the wall of a higher roof.
    bare: list[list[Point]]  # Where there is no roof.
    sheet: Sheet
    style: BuildingParams


def _plate(layout: Layout, sheet: Sheet, wide: Sheet, style: BuildingParams, bare) -> Plate:
    lines, hidden = [], []
    for border in _borders(layout, sheet):
        outline, edge, numbers = spread(
            border.points, [half * higher if other else half for half, other, higher
                            in zip(border.half, border.beside, border.higher)],
            [_overhang(wide, border, i, style) for i in range(len(border.points))])
        lines.append((outline, edge, [
            i is not None and not border.beside[i] and style.roof_overhang > 0 for i in numbers]))
        hidden += [(edge[k], edge[(k + 1) % len(edge)]) for k, i in enumerate(numbers)
                   if i is not None and border.beside[i] and border.higher[i] < 1
                   and math.dist(edge[k], edge[(k + 1) % len(edge)]) > 1e-4]
    return Plate(*lines[0], hidden, [*bare, *(edge[::-1] for _, edge, _ in lines[1:])], wide, style)


def _clash(plate: Plate, other: Plate, first: bool) -> list:
    """Where a roof has to make way for another one that is almost as high.

    What hangs over goes first, and then the roof that isn't the ``first``.
    """
    def yields(under):
        here, there, wall, other_wall = under
        if here is None or there is None:
            return None
        return True if (wall is None, first) > (other_wall is None, False) else None

    result = []
    for shape in combine([[plate.edge], [other.edge], [plate.outline], [other.outline]],
                         yields).get(True, ()):
        for part in pieces(shape):
            middle = tuple(sum(c) / len(part) for c in zip(*part))
            heights = plate.sheet.height(middle), other.sheet.height(middle)
            if None not in heights and (abs(heights[0] - heights[1])
                                        < plate.style.roof_thickness + 0.02):
                result.append(part)
    return result


def _top(mesh: MeshData, plate: Plate, above, blocked, openings) -> list[RoofEdge]:
    outline, edge, sheet, style = plate.outline, plate.edge, plate.sheet, plate.style
    material, thick = choice(ROOF, style.roof_material), style.roof_thickness
    patches = [outline for outline, _ in sheet.patches]
    blocked = [*above, *blocked]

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
                    if any(segment_position(lerp(a, b, 0.5), *line)[1] < 1e-3
                           and shared(a, b, *line) for line in plate.hidden):
                        continue  # Against the wall of a higher roof.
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
    for k in range(n):
        ends = [line[j] for line in (outline, edge) for j in (k, (k + 1) % n)]
        if not plate.free[k] or math.dist(*ends[:2]) < 1e-3:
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
    """Convex pieces of a wall that goes up to its sheet, or down to a roof section. Nothing if it
    has neither."""
    tops = highest(layout, index) if layout.sheets else top_of(layout, index)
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
