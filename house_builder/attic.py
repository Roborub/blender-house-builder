"""Rooms and windows up under the slopes of a roof. No ``bpy``."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .eaves import RoofEdge
from .meshdata import MeshData, cross, dot, face_normal, sub
from .openings import Hole, Placed, holes_on
from .plan import Layout, Point, area, contains, lerp
from .polygons import convex_pieces, simplify
from .regions import combine, pieces
from .shape import capped

UP = (0.0, 0.0, 1.0)
DOWN = (0.0, 0.0, -1.0)
SAME_PLANE = 0.02
LEAST = 1e-6  # Areas below this are nothing.


@dataclass(frozen=True)
class Cut:
    """The holes in one side of a wall that reach above its top."""

    start: Point  # On the side's surface.
    along: Point
    out: Point
    holes: list[Hole]
    boxes: list[tuple[float, float, float, float]]  # With their surrounds: ends and heights.

    def matches(self, p, normal) -> bool:
        away = (p[0] - self.start[0]) * self.out[0] + (p[1] - self.start[1]) * self.out[1]
        size = math.hypot(normal[0], normal[1])
        facing = abs(normal[0] * self.along[0] + normal[1] * self.along[1]) < 1e-3 * size
        return facing and abs(away) < SAME_PLANE

    def flat(self, p) -> Point:
        """A point on the surface, in metres along and up."""
        x, y = p[0] - self.start[0], p[1] - self.start[1]
        return x * self.along[0] + y * self.along[1], p[2]


def cuts(layout: Layout, placed: list[Placed]) -> list[Cut]:
    """For both sides of every wall with openings that reach above it."""
    result = []
    for i, wall in enumerate(layout.plan.walls):
        tall = [p for p in placed if p.wall == i and not p.problem and p.z1 > wall.height]
        for side in ((i, 0), (i, 1)) if tall else ():
            a, d = layout.start(side), layout.direction(side)
            out = (-d[1], d[0])
            length = layout.plan.length(wall)
            boxes = []
            for p in tall:
                u0, u1 = p.extent(side[1], length)
                wide, below, above = p.cover()
                boxes.append((u0 - wide, u1 + wide, p.z0 - below, p.z1 + above))
            start = (a[0] + out[0] * wall.thickness / 2, a[1] + out[1] * wall.thickness / 2)
            result.append(Cut(start, d, out, holes_on(layout.plan, tall, side), boxes))
    return result


def cut_at(found: list[Cut], p, normal) -> Cut | None:
    """The holes in the surface at a point. Several walls in one line can share it."""
    same = [c for c in found if c.matches(p, normal)]
    if len(same) < 2:
        return same[0] if same else None
    first = same[0]
    holes, boxes = [], []
    for cut in same:
        turn = 1.0 if dot((*cut.along, 0.0), (*first.along, 0.0)) > 0 else -1.0
        start = first.flat((*cut.start, 0.0))[0]
        for hole in cut.holes:
            ends = sorted((start + hole.u0 * turn, start + hole.u1 * turn))
            holes.append(replace(hole, outline=[(start + u * turn, z) for u, z in hole.outline],
                                 u0=ends[0], u1=ends[1]))
        for u0, u1, low, high in cut.boxes:
            boxes.append((*sorted((start + u0 * turn, start + u1 * turn)), low, high))
    return Cut(first.start, first.along, first.out, holes, boxes)


def without(outline: list[Point], holes: list[list[Point]]) -> list[list[Point]]:
    """What is left of a flat outline around some holes, as convex outlines."""
    outline = outline if area(outline) > 0 else outline[::-1]
    holes = [h if area(h) > 0 else h[::-1] for h in holes]
    found = combine([[outline], holes],
                    lambda u: True if u[0] is not None and u[1] is None else None)
    return [part for shape in found.get(True, ()) for piece in pieces(shape)
            for part in convex_pieces(piece)]


def cut_face(mesh: MeshData, points, normal, material: str, found: list[Cut]) -> None:
    """Add an upright face without the holes that go through it."""
    cut = cut_at(found, points[0], normal)
    if cut is None:
        mesh.face(points, normal, material)
        return
    outline = [cut.flat(p) for p in points]
    island = mesh.new_island()
    back = [cut.start[k] - points[0][k] for k in (0, 1)]
    shift = back[0] * cut.out[0] + back[1] * cut.out[1]
    for piece in without(outline, [h.outline for h in cut.holes]):
        mesh.face([(cut.start[0] + cut.along[0] * u - cut.out[0] * shift,
                    cut.start[1] + cut.along[1] * u - cut.out[1] * shift, z) for u, z in piece],
                  normal, material, island)


def cut_slope(mesh: MeshData, points, material: str, openings) -> None:
    """Add a slope of a roof without the openings in it."""
    outline = [p[:2] for p in points]
    inside = [o for o in openings if contains(outline, [sum(c) / len(o) for c in zip(*o)])]
    if not inside:
        mesh.face(points, UP, material)
        return
    n = face_normal(points)
    level, island = dot(n, points[0]), mesh.new_island()
    for piece in without(outline, inside):
        mesh.face([(x, y, (level - n[0] * x - n[1] * y) / n[2]) for x, y in piece], UP, material,
                  island)


def planes(roofs: list[RoofEdge]):
    """The outline of every slope, and its height above any point, seen from below."""
    result = []
    for roof in roofs:
        if roof.shaped and not roof.section:
            continue  # Its rooms go by the sheet itself.
        for k, corners in roof.slopes:
            if k in roof.gables:
                continue
            points = [(x, y, roof.low + h * roof.slope) for x, y, h in corners]
            n, p = face_normal(points), points[0]
            level = dot(n, p)
            outline = simplify([q[:2] for q in points])
            if abs(area(outline)) < 1e-6:
                continue
            result.append((outline if area(outline) > 0 else outline[::-1],
                           lambda q, n=n, level=level: (level - n[0] * q[0] - n[1] * q[1]) / n[2]))
    return highest(result) if any(roof.section for roof in roofs) else result


def below(polygon, slope: Point, level: float) -> list[Point]:
    """The part of a convex polygon where ``slope`` times the point is at most ``level``."""
    if math.hypot(*slope) < 1e-9:
        return polygon if level >= 0 else []
    result = []
    values = [slope[0] * p[0] + slope[1] * p[1] - level for p in polygon]
    for k, (p, v) in enumerate(zip(polygon, values)):
        q, w = polygon[k - 1], values[k - 1]
        if v * w < 0:
            result.append(lerp(p, q, v / (v - w)))
        if v <= 0:
            result.append(p)
    return result


def highest(planes) -> list:
    """The slopes of roofs that overlap, each only where no other one is above it."""
    split = [(part, level) for outline, level in planes for part in convex_pieces(outline)]
    result = []
    for i, (outline, level) in enumerate(split):
        holes = []
        for j, (other, over) in enumerate(split):
            if i == j:
                continue

            def gap(p, over=over, level=level):
                return level(p) - over(p)

            start = gap((0.0, 0.0))
            slope = (gap((1.0, 0.0)) - start, gap((0.0, 1.0)) - start)
            hole = below(other, slope, -start + (-1e-6 if j > i else 1e-6))
            if len(hole) > 2 and abs(area(hole)) > LEAST:
                holes.append(hole)
        result += [(part, level) for part in (without(outline, holes) if holes else [outline])]
    return result


def follows(layout: Layout, room, style) -> bool:
    """Whether a room reaches up to the roof."""
    return bool(style.ceiling and (style.vaulted or layout.sheet_over(room)))


def sheet_inside(layout: Layout, room, style):
    """The sheet that a room reaches up to, which is level from its flat ceiling on."""
    sheet = layout.sheet_over(room)
    return capped(sheet, style.ceiling_height) if sheet and has_cap(style) else sheet


def has_cap(style) -> bool:
    return style.ceiling and style.flat_ceiling


def slopes_above(layout: Layout, room, style, found: list) -> list:
    """The slopes over a room: of a sheet that was shaped by hand, or else what ``planes`` found."""
    sheet = sheet_inside(layout, room, style)
    return sheet.slopes() if sheet else found


def vault(ceiling: MeshData, room: list[Point], height: float, slopes, material: str,
          plaster: str, found: list[Cut], openings=()) -> None:
    """A ceiling that follows the slopes, and the walls from ``height`` up to it.

    Where no slope is above the room, the ceiling is flat. ``openings`` are for stairs.
    """
    def slope(under):
        inside, number, opening = under
        return None if inside is None or opening is not None else -1 if number is None else number

    shapes = combine([[room], [outline for outline, _ in slopes], openings], slope)
    for number, parts in shapes.items():
        def level(p, number=number):
            return height if number < 0 else max(height, slopes[number][1](p))

        for shape in parts:
            island = ceiling.new_island()
            for piece in pieces(shape):
                ceiling.face([(*p, level(p)) for p in piece], DOWN, material, island)
            if number < 0:
                continue
            for part in (shape, *shape.holes):
                n = len(part.points)
                for i, beside in enumerate(part.beside):
                    if beside[0] is not None and beside[1:] != (None, None):
                        continue  # The next slope starts here, or the stairs come up.
                    p, q = part.points[i], part.points[(i + 1) % n]
                    corners = [(*p, height), (*q, height), (*q, level(q)), (*p, level(p))]
                    corners = [c for k, c in enumerate(corners)
                               if math.dist(c, corners[k - 1]) > 1e-3]
                    if len(corners) > 2:
                        cut_face(ceiling, corners, (p[1] - q[1], q[0] - p[0], 0.0), plaster, found)


def rise(mesh: MeshData, sheet, points, height: float, plaster: str, found: list[Cut]) -> None:
    """The walls around a space from ``height`` up to the sheet over it, without a ceiling."""
    for p, q in zip(points, points[1:] + points[:1]):
        length = math.dist(p, q)
        tops = sheet.profile(p, q) if length > 1e-4 else []
        if not tops or max(z for _, z in tops) < height + 1e-3:
            continue
        flat = simplify([(0.0, height), (length, height),
                         *((u, max(height, z)) for u, z in tops[::-1])])
        corners = [(p[0] + (q[0] - p[0]) * u / length, p[1] + (q[1] - p[1]) * u / length, z)
                   for u, z in flat]
        cut_face(mesh, corners, (p[1] - q[1], q[0] - p[0], 0.0), plaster, found)


def spaces(layout: Layout, styles, roofs: list[RoofEdge]) -> list:
    """The space under the slopes in rooms that reach up there: convex outlines and heights."""
    found = planes(roofs) if any(s.vaulted for s in styles) else []
    result = []
    for room, style in zip(layout.rooms, styles):
        slopes = slopes_above(layout, room, style, found) if follows(layout, room, style) else []
        if not slopes:
            continue
        shapes = combine([[simplify(room.points)], [outline for outline, _ in slopes]],
                         lambda u: u[1] if u[0] is not None else None)
        for number, parts in shapes.items():
            result += [(part, slopes[number][1]) for shape in parts for piece in pieces(shape)
                       for part in convex_pieces(piece)]
    return result


def carve(mesh: MeshData, found: list) -> MeshData:
    """The mesh without what is inside of those spaces."""
    result = MeshData()
    islands: dict[int, int] = {}
    for i in range(len(mesh.faces)):
        rest = [mesh.points(i)]
        for outline, level in found:
            sides = [lambda p, a=a, b=b: (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1])
                     * (b[0] - a[0]) for a, b in zip(outline, outline[1:] + outline[:1])]
            sides.append(lambda p, level=level: p[2] - level(p))
            rest = [piece for face in rest for piece in _outside(face, sides)]
        island = islands.setdefault(mesh.islands[i], len(islands))
        for piece in rest:
            result.face(piece, mesh.normal(i), mesh.materials[i], island)
    result._island_count = len(islands)
    return result


def _outside(face, sides):
    """The parts of a convex face that are beyond any of the sides."""
    parts, inside = [], face
    for side in sides:
        beyond, inside = _split(inside, side)
        if beyond:
            parts.append(beyond)
        if not inside:
            return [face]
    return parts


def _split(face, side):
    """The parts of a convex face where ``side`` is above zero and below."""
    values = [side(p) for p in face]
    parts = [], []
    for k, (p, v) in enumerate(zip(face, values)):
        q, w = face[k - 1], values[k - 1]
        if v * w < 0:
            t = v / (v - w)
            for part in parts:
                part.append(tuple(a + (b - a) * t for a, b in zip(p, q)))
        if v >= 0:
            parts[0].append(p)
        if v <= 0:
            parts[1].append(p)
    result = []
    for part in parts:
        part = [p for k, p in enumerate(part) if math.dist(p, part[k - 1]) > 1e-4]
        big = len(part) > 2 and math.hypot(*face_area(part)) > 1e-5
        result.append(part if big else [])
    return result


def face_area(points):
    """Along the normal of a flat face, and as long as its area."""
    total = [0.0, 0.0, 0.0]
    for p, q in zip(points[1:], points[2:]):
        a, b = sub(p, points[0]), sub(q, points[0])
        total = [t + c / 2 for t, c in zip(total, cross(a, b))]
    return total
