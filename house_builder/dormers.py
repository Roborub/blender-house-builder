"""Dormers: small walls with windows that stand up out of a roof. No ``bpy``.

A dormer is made around the middle of its front, where that stands on the roof: x runs along
the front, y into the roof and z up. It leaves a hole in the roof. Where the room below follows
the roof, the ceiling opens up into it, and otherwise a panel closes its windows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .alignment import line_up
from .attic import without
from .eaves import RoofEdge
from .exterior_params import DormerParams, ExteriorParams
from .foundation import add_turned
from .guides import Span, parts, strongest
from .materials import CEILING, ROOF, TRIM, WALL, choices, in_room
from .meshdata import MeshData, dot, face_normal
from .opening_mesh import window_mesh
from .opening_params import WINDOW, OpeningParams, design
from .openings import Hole, Placed, hole_at, reveal
from .plan import Point, area, contains
from .polygons import convex_pieces
from .siding import add_boards
from .solids import DOWN, UP

WALLS = 0.12  # Thickness of the walls of a dormer.
SLAB = 0.12  # The same for its roof.
SIDE = 0.12  # Least wall beside and between the windows.
LOWEST = 0.4  # Front of a dormer.
FLATTEST = 0.15  # Rise per metre of a roof that can have dormers.
CORNER = (0.09, 0.028)  # Width and depth of the boards on the corners.


@dataclass
class Dormer:
    """One dormer. ``settle`` fills in what depends on the roof."""

    params: DormerParams
    point: Point  # The middle of its front.
    problem: str = ""
    uphill: Point = (0.0, 1.0)
    z: float = 0.0  # Height of the roof at the front.
    slope: float = 0.0  # Of the roof, up per metre in.
    thickness: float = 0.0  # Of the roof, upright.
    material: str = ROOF
    height: float = 0.0  # Of its front. Less than chosen where the roof ends too soon.
    room: int = -1  # That it opens into, or -1 if a panel closes it.
    windows: list[tuple[float, OpeningParams]] = field(default_factory=list)  # With their middles.

    # Shape

    @property
    def half(self) -> float:
        return self.params.width / 2

    @property
    def rise(self) -> float:
        """How steep its own roof is: along the slope of a shed, or to each side of a gable."""
        if self.params.roof == "GABLE":
            return math.tan(math.radians(self.params.roof_pitch))
        return min(math.tan(math.radians(self.params.shed_pitch)), self.slope * 0.6)

    @property
    def gabled(self) -> bool:
        return self.params.roof == "GABLE"

    @property
    def side_overhang(self) -> float:
        if self.gabled and self.rise > 1e-6:  # It must not hang down into the main roof.
            return min(self.params.overhang, max(0.0, self.height - 0.05) / self.rise)
        return self.params.overhang

    def under(self, x: float, y: float) -> float:
        """Height of the underside of its roof."""
        if self.gabled:
            return self.height + (self.half - abs(x)) * self.rise
        return self.height + y * self.rise

    def meet(self, x: float, extra: float = 0.0) -> float:
        """How far in its roof meets a slope that is ``extra`` below the main one."""
        steep = self.slope - (0.0 if self.gabled else self.rise)
        return (self.under(x, 0.0) + extra) / max(steep, 1e-3)

    def across(self, half: float) -> list[float]:
        """Its sides, with the ridge between them."""
        return [-half, 0.0, half] if self.gabled else [-half, half]

    def outline(self, half: float, start: float, extra: float) -> list[Point]:
        """Where it meets a slope, seen from above."""
        return [(-half, start), (half, start),
                *((x, self.meet(x, extra)) for x in self.across(half)[::-1])]

    def turned(self, points: list[Point]) -> list[Point]:
        """From around the dormer to the plan."""
        (x0, y0), (a, b) = self.point, self.uphill
        return [(x0 + x * b + y * a, y0 - x * a + y * b) for x, y in points]

    @property
    def roof_hole(self) -> list[Point]:
        return self.turned(self.outline(self.half, 0.0, 0.0))

    @property
    def ceiling_hole(self) -> list[Point]:
        return self.turned(self.outline(self.half - WALLS, WALLS, self.thickness))

    @property
    def cover(self) -> list[Point]:
        """All that it covers of the roof."""
        return self.turned(self.outline(self.half + self.side_overhang, 0.0, SLAB))


# Finding a place


def slopes_of(edges: list[RoofEdge]):
    """Every slope of a storey's roofs: its roof, number, outline and upper plane."""
    for roof in edges:
        for k, corners in roof.slopes:
            outline = [c[:2] for c in corners]
            if k in roof.gables or abs(area(outline)) < 1e-6:
                continue
            points = [(x, y, roof.top + h * roof.slope) for x, y, h in corners]
            normal = face_normal(points)
            if normal[2] < 0:
                normal = tuple(-c for c in normal)
            yield roof, k, outline, normal, dot(normal, points[0])


@dataclass
class Spot:
    """Where a new dormer goes, and what it lines up with."""

    point: Point
    span: Span  # The wall below the slope.
    lines: list  # Pairs of points in space.


def hit_slope(edges: list[RoofEdge], origin, ray):
    """How far along a ray it comes to a slope from above, and which slope that is."""
    best = None
    for found in slopes_of(edges):
        _, _, outline, normal, level = found
        towards = dot(normal, ray)
        if towards > -1e-9:
            continue
        far = (level - dot(normal, origin)) / towards
        p = [o + r * far for o, r in zip(origin, ray)]
        if far > 0 and contains(outline, p[:2]) and (best is None or far < best[0]):
            best = far, found, tuple(p)
    return best


def snap_dormer(width: float, point: Point, slope, others: list[Dormer], openings, grid: float,
                reach: float) -> Spot:
    """Line a dormer up with the wall, windows and other dormers, or else with the grid.

    ``openings`` are the middle, front, width, bottom and top of doors and windows of any storey.
    Without a ``reach`` nothing pulls but the grid.
    """
    roof, k, _, normal, level = slope
    a, b = roof.wall[k], roof.wall[(k + 1) % len(roof.wall)]
    length = max(math.dist(a, b), 1e-6)
    d = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    up = (-d[1], d[0])

    def split(p):
        x, y = p[0] - a[0], p[1] - a[1]
        return x * d[0] + y * d[1], x * up[0] + y * up[1]

    def join(u, v):
        return a[0] + d[0] * u + up[0] * v, a[1] + d[1] * u + up[1] * v

    def height(p):
        return (level - normal[0] * p[0] - normal[1] * p[1]) / normal[2]

    u, v = split(point)
    marks, rows = [], []
    for middle, front, wide, low, high in openings:
        if front[0] * up[0] + front[1] * up[1] < -0.999:
            at, away = split(middle)
            marks += [(m, (at, away, low, high)) for m in
                      line_up(width, [(at - wide / 2, at + wide / 2, low, high)])]
    for other in others:
        if other.problem or dot((*other.uphill, 0.0), (*up, 0.0)) < 0.999:
            continue
        at, away = split(other.point)
        rows.append(away)
        half = other.params.width / 2
        marks += [(m, (at, away, other.z, other.z)) for m in
                  line_up(width, [(at - half, at + half, other.z, other.z)])]
    lines = []
    caught = strongest(parts(0.0, length) + [m for m, _ in marks], u, reach) if reach else None
    row = min(rows, key=lambda r: abs(r - v), default=math.inf)
    if reach and abs(row - v) < min(reach, 0.5):
        v = row
    elif grid:
        v = round(v / grid) * grid
    if caught is not None:
        u = caught
    elif grid:
        u = round(u / grid) * grid
    spot = join(u, v)
    for mark, (_, away, low, high) in marks:
        if caught is not None and abs(mark.at - caught) < 1e-4:
            here, there = join(mark.line, v), join(mark.line, away)
            if low == high:  # Another dormer.
                lines.append(((*here, height(here)), (*there, height(there))))
            else:
                wall = join(mark.line, min(0.0, away) - 0.03)
                lines += [((*here, height(here)), (*wall, roof.low)),
                          ((*wall, roof.low), (*wall, low))]
    return Spot(spot, Span(a, b, 0.0, roof.low), lines)


def settle(dormers: list[Dormer], edges: list[RoofEdge], rooms) -> None:
    """Stand dormers on the slopes below them, and tell which can't be there.

    ``rooms`` has the outlines of the rooms that follow the roof, by number.
    """
    taken: list[Dormer] = []
    for dormer in dormers:
        dormer.problem = "There is no roof here"
        x, y = dormer.point
        found = [(level - n[0] * x - n[1] * y) / n[2] if contains(outline, (x, y)) else None
                 for _, _, outline, n, level in slopes_of(edges)]
        best = max((z for z in found if z is not None), default=None)  # Of roofs that overlap.
        if best is not None:
            roof, _, outline, normal, level = list(slopes_of(edges))[found.index(best)]
            _stand(dormer, roof, outline, normal, level)
        if dormer.problem:
            continue
        if any(_overlap(dormer.cover, other.cover) for other in taken):
            dormer.problem = "It overlaps another dormer"
            continue
        taken.append(dormer)
        hole = _shrunk(dormer.ceiling_hole)
        dormer.room = next((number for number, room in rooms.items()
                            if all(contains(room, p) for p in hole)), -1)


def _stand(dormer: Dormer, roof: RoofEdge, outline, normal, level) -> None:
    flat = math.hypot(normal[0], normal[1])
    x, y = dormer.point
    dormer.z = (level - normal[0] * x - normal[1] * y) / normal[2]
    dormer.slope = flat / normal[2]
    dormer.thickness = roof.top - roof.low
    dormer.material = roof.material
    if dormer.slope < FLATTEST:
        dormer.problem = "The roof is too flat here"
        return
    dormer.uphill = (-normal[0] / flat, -normal[1] / flat)
    dormer.height = _height(dormer, outline)
    if dormer.height < LOWEST:
        dormer.height = LOWEST  # For the preview.
        dormer.problem = "There is too little roof above it. Place it lower or make it narrower"
        return
    dormer.windows = _windows(dormer)
    cover = _shrunk(dormer.cover)
    dormer.problem = ""
    if not all(contains(outline, p) for p in cover[:2]):
        dormer.problem = "It reaches past the side of the roof"
    elif not all(contains(outline, p) for p in cover[2:]):
        dormer.problem = "The roof ends before the dormer meets it"


def _height(dormer: Dormer, outline) -> float:
    """The height of the front, so that its roof ends before the slope does."""
    dormer.height = high = dormer.params.height
    deep = max(SLAB, dormer.thickness)  # Its ceiling meets that of the room below the roof.
    for x in dormer.across(dormer.half + dormer.side_overhang):
        start, ahead = dormer.turned([(x, 0.0), (x, 1.0)])
        far = [far for far in _crossings(outline, start, ahead) if far > 0]
        if far:
            higher = dormer.under(x, 0.0) - dormer.height
            steep = dormer.slope - (0.0 if dormer.gabled else dormer.rise)
            high = min(high, (min(far) - 0.03) * steep - deep - higher)
    return high


def _crossings(outline, start: Point, ahead: Point) -> list[float]:
    """How far along a line it crosses an outline, in steps from ``start`` to ``ahead``."""
    d = (ahead[0] - start[0], ahead[1] - start[1])
    result = []
    for p, q in zip(outline, outline[1:] + outline[:1]):
        a, b = ((r[0] - start[0]) * d[1] - (r[1] - start[1]) * d[0] for r in (p, q))
        if (a > 0) != (b > 0):
            at = [m + (n - m) * a / (a - b) for m, n in zip(p, q)]
            result.append((at[0] - start[0]) * d[0] + (at[1] - start[1]) * d[1])
    return result


def _shrunk(points: list[Point]) -> list[Point]:
    """Pulled in by a hair, so that touching is allowed."""
    middle = [sum(c) / len(points) for c in zip(*points)]
    return [tuple(c + (m - c) * 2e-3 for c, m in zip(p, middle)) for p in points]


def _overlap(one: list[Point], other: list[Point]) -> bool:
    """Whether two convex outlines share any ground."""
    for shape in (one, other):
        for (x0, y0), (x1, y1) in zip(shape, shape[1:] + shape[:1]):
            spans = [[(x - x0) * (y1 - y0) - (y - y0) * (x1 - x0) for x, y in points]
                     for points in (one, other)]
            if max(spans[0]) <= min(spans[1]) + 1e-6 or max(spans[1]) <= min(spans[0]) + 1e-6:
                return False
    return True


def _windows(dormer: Dormer) -> list[tuple[float, OpeningParams]]:
    """The windows next to each other, made smaller where they don't fit."""
    p = dormer.params
    if not p.windows:
        return []
    look = replace(design(WINDOW, p.design), shutters="NONE", window_material=p.window_material,
                   glass_material=p.glass_material, width=p.window_width, height=p.window_height)
    side, below, above = Placed(look, 0, 0.0, 0).cover()
    room = (p.width - 2 * CORNER[0] - SIDE) / p.windows
    low = max(0.0, dormer.slope * WALLS - dormer.thickness) + 0.03 + below
    high = dormer.height - 0.05 - above
    width, height = min(look.width, room - 2 * side - SIDE / 2), min(look.height, high - low)
    if width < 0.2 or height < 0.2:
        return []
    look = replace(look, width=width, height=height)
    look = replace(look, bottom=low + (high - low - look.height) / 2)
    return [((k + 0.5 - p.windows / 2) * room, look) for k in range(p.windows)]


# Building


def add_dormer(meshes: dict[str, MeshData], dormer: Dormer, exterior: ExteriorParams,
               ceiling: str) -> None:
    """Its walls and roof go to the part "Dormers", and what the room sees to "Ceiling"."""
    outside, inside = dormer_meshes(dormer, exterior)
    inside.materials = [in_room(ceiling, dormer.room)] * len(inside.faces)
    for name, mesh in (("Dormers", outside), ("Ceiling", inside)):
        mesh.move((0.0, 0.0, dormer.z))
        add_turned(meshes[name], mesh, dormer.point, dormer.uphill)


def dormer_meshes(dormer: Dormer, exterior: ExteriorParams) -> tuple[MeshData, MeshData]:
    """The outside and the inside, around the middle of the front."""
    outside, inside = MeshData(), MeshData()
    _outside_walls(outside, dormer, exterior)
    _roof(outside, dormer)
    _inside(inside, dormer)
    return outside, inside


def windows_mesh(dormer: Dormer) -> MeshData:
    mesh = MeshData()
    for x, look in dormer.windows:
        made = window_mesh(look, WALLS)
        made.paint(choices(look))
        made.move((x, WALLS / 2, look.bottom))
        mesh.take(made, [True] * len(made.faces))
    return mesh


def _outside_walls(mesh: MeshData, dormer: Dormer, exterior: ExteriorParams) -> None:
    half, high = dormer.half, dormer.height
    front = [(-half, 0.0), (half, 0.0),
             *((x, dormer.under(x, 0.0)) for x in dormer.across(half)[::-1])]
    boxes = []
    for x, look in dormer.windows:
        side, below, above = Placed(look, 0, 0.0, 0).cover()
        boxes.append((x - look.width / 2 - side, x + look.width / 2 + side,
                      look.bottom - below, look.bottom + look.height + above))
    boards = exterior.siding in {"LAP", "SHIPLAP", "BATTENS"} and exterior.corner_boards

    def on_front(u, depth, z):
        return u, -depth, z

    _wall(mesh, on_front, (1.0, 0.0), front, [h.outline for h in _holes(dormer)], boxes, exterior)
    if boards:
        w, depth = CORNER
        for u0, u1 in ((-half - depth, -half + w), (half - w, half + depth)):
            _board(mesh, on_front, [(u0, 0.0), (u1, 0.0), (u1, high), (u0, high)])
    back = dormer.meet(half)
    for sign in (-1, 1):
        def on_side(u, depth, z, sign=sign):
            return sign * (half + depth), u * sign, z

        shape = [(0.0, 0.0), (sign * back, dormer.slope * back), (0.0, high)]
        _wall(mesh, on_side, (0.0, float(sign)), shape, [], [], exterior)
        if boards and back > CORNER[0]:
            w = CORNER[0]
            _board(mesh, on_side, [(0.0, 0.0), (sign * w, dormer.slope * w),
                                   (sign * w, dormer.under(half, w)), (0.0, high)])


def _wall(mesh, at, d, shape, holes, boxes, exterior) -> None:
    """One side: its flat face, and the siding on it."""
    shape = shape if area(shape) > 0 else shape[::-1]
    out = (d[1], -d[0], 0.0)
    island = mesh.new_island()
    for piece in without(shape, holes):
        mesh.face([at(u, 0.0, z) for u, z in piece], out, WALL, island)
    add_boards(mesh, lambda p, depth: at(p[0], depth, p[1]), d, shape, boxes, exterior)


def _board(mesh, at, shape) -> None:
    """A flat board on a wall."""
    depth = CORNER[1]
    face = [at(u, depth, z) for u, z in shape]
    back = [at(u, 0.0, z) for u, z in shape]
    middle = [sum(c) / len(shape) / 2 for c in zip(*face, *back)]
    out = [f - b for f, b in zip(face[0], back[0])]
    mesh.face(face, tuple(out), TRIM)
    for k in range(len(shape)):
        side = [back[k - 1], back[k], face[k], face[k - 1]]
        normal = face_normal(side)
        away = [sum(p[i] for p in side) / 4 - middle[i] for i in range(3)]
        mesh.face(side, normal if dot(normal, away) > 0 else tuple(-c for c in normal), TRIM)


def _roof(mesh: MeshData, dormer: Dormer) -> None:
    half, side, front = dormer.half, dormer.side_overhang, -dormer.params.overhang
    under, meet = dormer.under, dormer.meet
    xs = dormer.across(half + side)
    for x0, x1 in zip(xs, xs[1:]):
        top = [(x0, front), (x1, front), (x1, meet(x1, SLAB)), (x0, meet(x0, SLAB))]
        mesh.face([(x, y, under(x, y) + SLAB) for x, y in top], UP, dormer.material)
        rim = [(x0, front, under(x0, front)), (x1, front, under(x1, front)),
               (x1, front, under(x1, front) + SLAB), (x0, front, under(x0, front) + SLAB)]
        mesh.face(rim, (0.0, -1.0, 0.0), TRIM)
        # Underneath, in front and beside the walls.
        inner = [min(max(x, -half), half) for x in (x0, x1)]
        strips = [[(inner[0], front), (inner[1], front), (inner[1], 0.0), (inner[0], 0.0)]]
        for x, edge in zip((x0, x1), inner):
            strips.append([(x, front), (edge, front), (edge, meet(edge)), (x, meet(x))])
        for strip in strips:
            if abs(area(strip)) > 1e-5:
                mesh.face([(x, y, under(x, y)) for x, y in strip], DOWN, TRIM)
    for x in (xs[0], xs[-1]):
        mesh.face([(x, front, under(x, front)), (x, front, under(x, front) + SLAB),
                   (x, meet(x, SLAB), under(x, meet(x, SLAB)) + SLAB),
                   (x, meet(x), under(x, meet(x)))], (x, 0.0, 0.0), TRIM)


def _holes(dormer: Dormer) -> list[Hole]:
    return [hole_at(look, x, look.bottom) for x, look in dormer.windows]


def _inside(mesh: MeshData, dormer: Dormer) -> None:
    holes = _holes(dormer)
    half = dormer.half - WALLS
    if holes:
        reveal(mesh, lambda u, z: (u, 0.0, z), lambda u, z: (u, WALLS, z), holes, 0.0,
               dormer.height + half * 2, (1.0, 0.0), CEILING)
    if dormer.room < 0:
        for hole in holes:  # Nobody can look out, so close it.
            mesh.face([(u, WALLS, z) for u, z in hole.outline], (0.0, -1.0, 0.0), CEILING)
        return

    def main(y):  # The ceiling of the room.
        return dormer.slope * y - dormer.thickness

    xs = dormer.across(half)
    shape = [(-half, main(WALLS)), (half, main(WALLS)),
             *((x, dormer.under(x, WALLS)) for x in xs[::-1])]
    island = mesh.new_island()
    for piece in without(shape, [h.outline for h in holes]):
        mesh.face([(u, WALLS, z) for u, z in piece], (0.0, 1.0, 0.0), CEILING, island)
    for x in (-half, half):
        back = dormer.meet(x, dormer.thickness)
        mesh.face([(x, WALLS, main(WALLS)), (x, back, main(back)),
                   (x, WALLS, dormer.under(x, WALLS))], (-x, 0.0, 0.0), CEILING)
    for x0, x1 in zip(xs, xs[1:]):
        ends = [(x0, WALLS), (x1, WALLS), (x1, dormer.meet(x1, dormer.thickness)),
                (x0, dormer.meet(x0, dormer.thickness))]
        for piece in convex_pieces(ends):
            mesh.face([(x, y, dormer.under(x, y)) for x, y in piece], DOWN, CEILING)
