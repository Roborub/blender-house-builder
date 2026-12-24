"""Roof sections: outlines that were drawn on a storey, each with a roof of its own. No ``bpy``.

They can overlap, and then the higher roof shows, so that valleys come by themselves. Every roof
is made whole first. After that, what is inside of another one is taken out of it.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import lru_cache

from .attic import below, without
from .building_params import ROOFS, BuildingParams
from .eaves import RoofEdge
from .materials import ROOF, in_room
from .meshdata import MeshData, _axes, dot, face_normal
from .params import material_setting, setting
from .plan import Fold, Front, Layout, Point, area, contains, lerp, segment_position
from .polygons import convex_pieces, simplify
from .regions import combine, joined, pieces

SHAPES = (
    *(r for r in ROOFS if r[0] in {"HIP", "GABLE"}),
    ("SHED", "Shed", "One slope, up from one side"),
    next(r for r in ROOFS if r[0] == "FLAT"),
)
UPRIGHT = 90.0
TIE = 2e-4  # By how much one of two roofs gives way where they have a face in common.
LEAST = 1e-6  # Areas below this are nothing.


@dataclass(frozen=True)
class SectionParams:
    """The roof of one section."""

    roof: str = setting("GABLE", "Roof", "Shape of the roof", unit="NONE", items=SHAPES)
    turn: int = setting(0, "Direction", "Turns the ridge, or the side that a shed roof slopes to",
                        0, 3, "NONE")
    roof_pitch: float = setting(
        35.0, "Pitch", "Roof slope in degrees", 5.0, 70.0, "NONE"
    )
    height: float = setting(
        0.0, "Raise", "How much higher than the walls the roof starts. Walls fill the gap. It can "
        "be lower where there are no rooms below", -3.0, 10.0
    )
    roof_overhang: float = setting(
        0.3, "Overhang", "How far the roof extends past its outline", 0.0, 1.5
    )
    roof_thickness: float = setting(0.2, "Edge", "Height of the roof's edge", 0.02, 1.0)
    roof_material: str = material_setting(ROOF, "Roof")


@dataclass(frozen=True)
class Section:
    """An outline on the plan with its settings. It runs counter-clockwise."""

    points: tuple[Point, ...]
    params: SectionParams = SectionParams()
    name: str = ""
    # What was shaped by hand, with heights from where its roof starts. See section_shape.py.
    tops: tuple[tuple[int, float], ...] = ()  # The corners that have a height.
    folds: tuple[Fold, ...] = ()
    fronts: tuple[Front, ...] = ()

    def sides(self):
        return zip(self.points, self.points[1:] + self.points[:1])


def section(points, params: SectionParams = SectionParams(), name: str = "") -> Section | None:
    """A section with a tidy outline, or None if that is no area."""
    points = [(round(p[0], 5), round(p[1], 5)) for p in points]
    points = [p for k, p in enumerate(points) if math.dist(p, points[k - 1]) > 0.01]
    if len(points) < 3 or abs(area(points)) < 0.05:
        return None
    points = simplify(points)
    return Section(tuple(points if area(points) > 0 else points[::-1]), params, name)


def angles_of(one: Section) -> list[float]:
    """How steep the roof is above each side: 90 for a gable, 0 for the pitch it has."""
    kind, sides = one.params.roof, list(one.sides())
    if kind not in {"GABLE", "SHED"}:
        return [0.0] * len(sides)
    a, b = max(sides, key=lambda side: round(math.dist(*side), 3))
    length = math.dist(a, b)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    for _ in range(one.params.turn):
        d = (-d[1], d[0])
    result = []
    for k, (p, q) in enumerate(sides):
        size = math.dist(p, q)
        e = ((q[0] - p[0]) / size, (q[1] - p[1]) / size)
        along = e[0] * d[0] + e[1] * d[1]
        if kind == "SHED":
            result.append(0.0 if along > 0.7 else UPRIGHT)
        else:  # The ends of the ridge, but not where the outline turns inwards.
            out = _turn(one.points, k) > 0 and _turn(one.points, (k + 1) % len(sides)) > 0
            result.append(UPRIGHT if abs(along) < 0.7 and out else 0.0)
    return result


def _turn(points, k: int) -> float:
    a, b, c = points[k - 1], points[k], points[(k + 1) % len(points)]
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])


def level_of(one: Section, layout: Layout, heights) -> float:
    """Where its roof starts: on the walls of the rooms below, and higher if it is raised."""
    under = [r for r in layout.rooms if overlap(one.points, r.centre) > 0.05]
    if under:
        return max(heights[r.component] for r in under) + max(0.0, one.params.height)
    top = max((w.height for w in layout.plan.walls), default=2.7)
    return max(0.5, top + one.params.height)


def overlap(one, other) -> float:
    """The area that two outlines share."""
    return _overlap(tuple(map(tuple, one)), tuple(map(tuple, other)))


@lru_cache(4096)
def _overlap(one, other) -> float:
    if any(max(p[k] for p in a) < min(p[k] for p in b)
           for a, b in ((one, other), (other, one)) for k in (0, 1)):
        return 0.0
    found = combine([[list(one)], [list(other)]], lambda u: None if None in u else True)
    return sum(area(s.points) - sum(abs(area(h.points)) for h in s.holes)
               for s in found.get(True, ()))


@dataclass
class Outline:
    """What add_roof needs to know about one piece of a section."""

    points: list[Point]
    wall: list[float]
    over: list[float]
    upright: set[int]
    angles: list[float]
    holed: bool


def outlines_of(one: Section, layout: Layout, level: float, above, higher=()) -> list[Outline]:
    """Its area without what the storey above covers. There it leans on the wall.

    It leans on the ``higher`` sections beside it too.
    """
    walls = [(*layout.plan.ends(w), w.thickness / 2) for w in layout.plan.walls]
    rooms = [r.centre for r in layout.rooms
             if r.height > level + 0.01]  # It leans on those too.
    chosen, sides = angles_of(one), list(one.sides())
    halves = [max((h for a, b, h in walls if touches(side, (a, b))), default=0.0)
              for side in sides]
    result = []
    higher = [list(s.points) for s in higher]
    for shapes in combine([[list(one.points)], rooms, above, higher], lambda u: True if (
            u[0] is not None and u[1] is None and u[2] is None) else None).values():
        for shape in shapes:
            for hole in shape.holes:
                shape = joined(shape, hole)
            made = Outline(shape.points, [], [], set(), [], bool(shape.holes))
            n = len(shape.points)
            tiers = whole_lines(shape.points, {
                i for i, beside in enumerate(shape.beside)
                if beside is not None and beside[3] is not None and not any(
                    contains(s, _inside(shape.points, i)) for s in higher)})
            for i, beside in enumerate(shape.beside):
                middle = lerp(shape.points[i], shape.points[(i + 1) % n], 0.5)
                half, angle = next(((h, t) for h, t, (a, b) in zip(halves, chosen, sides)
                                    if segment_position(middle, a, b)[1] < 0.01
                                    and 0 < segment_position(middle, a, b)[0] < math.dist(a, b)),
                                   (0.0, 0.0))
                raised = i in tiers
                leans = raised or beside is None or any(b is not None for b in beside[1:3])
                if leans:
                    made.upright.add(i)
                made.wall.append(0.0 if raised or beside is None or beside[2] is not None
                                 else -half if leans else half)
                made.over.append(0.0 if leans else one.params.roof_overhang)
                made.angles.append(0.0 if leans else angle)
            result.append(made)
    return result


def touches(side, wall) -> bool:
    """Whether a wall runs along a side, at least for a part of it."""
    (a, b), length = side, math.dist(*side)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    away = [abs((p[0] - a[0]) * d[1] - (p[1] - a[1]) * d[0]) for p in wall]
    low, high = sorted((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1] for p in wall)
    return max(away) < 0.05 and min(high, length) - max(low, 0.0) > 0.05


def whole_lines(points, chosen: set[int]) -> set[int]:
    """Those of the chosen edges that no other edge continues in the same line."""
    n = len(points)
    result = set(chosen)
    while True:
        gone = {i for i in result for k, corner in (((i - 1) % n, i), ((i + 1) % n, (i + 1) % n))
                if k not in result and abs(_turn(points, corner)) < 1e-3}
        if not gone:
            return result
        result -= gone


def _inside(points, i: int) -> Point:
    """A point just inside of the middle of an edge."""
    a, b = points[i], points[(i + 1) % len(points)]
    length = math.dist(a, b)
    return ((a[0] + b[0]) / 2 + (a[1] - b[1]) / length * 0.02,
            (a[1] + b[1]) / 2 + (b[0] - a[0]) / length * 0.02)


def style_of(params: SectionParams) -> BuildingParams:
    return BuildingParams(
        roof="FLAT" if params.roof == "FLAT" else "HIP", roof_pitch=params.roof_pitch,
        roof_overhang=params.roof_overhang, roof_thickness=params.roof_thickness,
        roof_material=params.roof_material)


# Taking roofs out of each other


@dataclass
class Space:
    """A convex part of a roof's inside: planes with everything behind them. The outer ones
    can be shared with a face of another roof."""

    planes: list[tuple[tuple[float, float, float], float, bool]]


def spaces_of(roof: RoofEdge, houses) -> list[Space]:
    """All that is inside of a roof. Above the ``houses`` that goes down into the rooms."""
    tops = []
    for k, corners in roof.slopes:
        if k not in roof.gables:
            points = [(x, y, roof.top + h * roof.slope) for x, y, h in corners]
            tops.append(([p[:2] for p in points], face_normal(points), points[0]))
    if not roof.slopes:
        tops.append((roof.edge, (0.0, 0.0, 1.0), (*roof.edge[0], roof.top)))
    result = []
    for outline, n, p in tops:
        if abs(area(outline)) < LEAST:
            continue
        outline = outline if area(outline) > 0 else outline[::-1]
        n = n if n[2] > 0 else tuple(-c for c in n)
        found = combine([[outline], [roof.wall], houses], lambda u: None if u[0] is None else (
            u[1] is not None and u[2] is not None))
        for deep, shapes in found.items():
            for shape in shapes:
                for part in (q for piece in pieces(shape) for q in convex_pieces(piece)):
                    planes = [(n, dot(n, p), True)]
                    if not deep:
                        planes.append(((0.0, 0.0, -1.0), -roof.low, True))
                    for a, b in zip(part, part[1:] + part[:1]):
                        length = math.dist(a, b)
                        out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length, 0.0)
                        middle = lerp(a, b, 0.5)
                        outer = along_any(middle, (roof.edge, roof.wall, *houses))
                        planes.append((out, dot(out, (*a, 0.0)), outer))
                    result.append(Space(planes))
    return result


def along_any(p, outlines) -> bool:
    return any(_along(p, outline) for outline in outlines)


def _along(p, outline) -> bool:
    return any(math.dist(a, b) > 1e-5 and segment_position(p, a, b)[1] < 1e-3
               and -1e-3 < segment_position(p, a, b)[0] < math.dist(a, b) + 1e-3
               for a, b in zip(outline, outline[1:] + outline[:1]))


_cut: OrderedDict = OrderedDict()  # What cut_away made of the last meshes.


def cut_away(mesh: MeshData, spaces: list[tuple[Space, bool]]) -> MeshData:
    """The mesh without what is inside of other roofs. Where a face is shared, it stays if the
    space comes with False.

    Most of a roof stays as it was between two updates of a house, so the last results are kept.
    The caller gets a copy, because more is added to it and it is painted.
    """
    if not mesh.faces:
        return MeshData()
    corners = list(zip(*mesh.vertices))
    low, high = [min(c) for c in corners], [max(c) for c in corners]
    near = [(tuple(space.planes), wins) for space, wins in spaces
            if not any(level + TIE < sum(min(n * a, n * b) for n, a, b in zip(normal, low, high))
                       for normal, level, _ in space.planes)]
    key = (tuple(mesh.vertices), tuple(mesh.faces), tuple(mesh.materials), tuple(mesh.rooms),
           tuple(mesh.islands), tuple(mesh._shifts.items()), tuple(near))
    if key not in _cut:
        _cut[key] = _cut_away(mesh, near)
        if len(_cut) > 200:
            _cut.popitem(last=False)
    _cut.move_to_end(key)
    return _cut[key].copy()


def _cut_away(mesh: MeshData, spaces) -> MeshData:
    result = MeshData()
    islands: dict[int, int] = {}
    for i in range(len(mesh.faces)):
        points, n = mesh.points(i), mesh.normal(i)
        near = [s for s in spaces if not _is_outside(points, s[0])]
        island = islands.setdefault(mesh.islands[i], len(islands))
        material = in_room(mesh.materials[i], mesh.rooms[i])
        shift = mesh.shift_of(i)
        if not near:
            result.face(points, n, material, island, shift=shift)
            continue
        ux, uy = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)) if abs(n[2]) > 0.999 else _axes(n)
        o = points[0]
        flat = [tuple(sum((p[k] - o[k]) * axis[k] for k in range(3)) for axis in (ux, uy))
                for p in points]
        us, vs = zip(*flat)
        box = [(min(us) - 0.01, min(vs) - 0.01), (max(us) + 0.01, min(vs) - 0.01),
               (max(us) + 0.01, max(vs) + 0.01), (min(us) - 0.01, max(vs) + 0.01)]
        flat = flat if area(flat) > 0 else flat[::-1]
        own = convex_pieces(flat)
        holes = []
        for planes, wins in near:
            part = box
            for normal, level, outer in planes:
                # Only for faces in the same plane. Elsewhere it would leave slivers.
                same = outer and abs(dot(normal, n)) > 0.99999
                more = (TIE if wins else -TIE) if same else 0.0
                part = below(part, (dot(normal, ux), dot(normal, uy)),
                             level + more - dot(normal, o))
                if len(part) < 3:
                    break
            if len(part) > 2 and any(_overlaps(part, p) for p in own):
                holes.append(part)
        if not holes:
            result.face(points, n, material, island, shift=shift)
            continue
        for piece in remains(flat, holes):
            piece = simplify(piece)
            if len(piece) < 3 or abs(area(piece)) < 1e-5:
                continue
            result.face([tuple(o[k] + u * ux[k] + v * uy[k] for k in range(3)) for u, v in piece],
                        n, material, island, shift=shift)
    result._island_count = len(islands)
    return result


def _is_outside(points, planes) -> bool:
    """Whether all points are in front of one of the planes."""
    for (x, y, z), level, _ in planes:
        level += TIE
        for p in points:
            if x * p[0] + y * p[1] + z * p[2] <= level:
                break
        else:
            return True
    return False


def _overlaps(one, other) -> bool:
    """Whether two convex outlines share an area. ``other`` runs counter-clockwise."""
    for a, b in zip(other, other[1:] + other[:1]):
        out = (b[1] - a[1], a[0] - b[0])
        one = below(one, out, out[0] * a[0] + out[1] * a[1])
        if len(one) < 3:
            return False
    return abs(area(one)) > LEAST


def remains(outline, holes) -> list[list[Point]]:
    """The same as attic.without, but it checks the result, because so many roofs can meet here
    that corners almost touch. Then it cuts piece by piece, which is safe but makes more faces."""
    parts = convex_pieces(outline if area(outline) > 0 else outline[::-1])
    for hole in holes:
        hole = hole if area(hole) > 0 else hole[::-1]
        left = []
        for part in parts:
            for a, b in zip(hole, hole[1:] + hole[:1]):
                length = math.dist(a, b)
                if length < 1e-7:
                    continue
                out = ((b[1] - a[1]) / length, (a[0] - b[0]) / length)
                level = out[0] * a[0] + out[1] * a[1]
                left.append(below(part, (-out[0], -out[1]), -level))
                part = below(part, out, level)
                if len(part) < 3:
                    break
        parts = [p for p in left if len(p) > 2 and abs(area(p)) > LEAST]
    size = sum(area(p) for p in parts)
    if size < 1e-5:
        return []
    whole = without(outline, holes)
    good = abs(sum(abs(area(p)) for p in whole) - size) < 2e-3 * max(1.0, size)
    return whole if good else parts


# Following the walls


def carried(one: Section, plan, ends, moved) -> Section:
    """The section with the corners that were on walls still there after those moved."""
    points = []
    for p in one.points:
        for index, (wall, new) in enumerate(zip(plan.walls, ends)):
            old = plan.ends(wall)
            near = [k for k in (0, 1) if math.dist(old[k], p) < 0.02]
            if near:
                p = new[near[0]]
                break
            along, away = segment_position(p, *old)
            if index in moved and away < 0.02 and 0 < along < math.dist(*old):
                p = (p[0] + new[0][0] - old[0][0], p[1] + new[0][1] - old[0][1])
                break
        points.append(p)
    from .section_shape import reshaped

    return reshaped(one, points) or one if points != list(one.points) else one


def section_at(sections, p: Point) -> int | None:
    """The smallest section around a point."""
    found = [(abs(area(list(s.points))), i) for i, s in enumerate(sections)
             if contains(list(s.points), p)]
    return min(found)[1] if found else None


def turned(one: Section) -> Section:
    """The ridge the other way, or a shed roof to the next side."""
    count = 4 if one.params.roof == "SHED" else 2
    return replace(one, params=replace(one.params, turn=(one.params.turn + 1) % count))
