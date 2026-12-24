"""Staircases: steps, railings, and the opening in the floor above. No ``bpy``.

Stairs start at the origin and go up along +Y. X is to the right.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .materials import FLOOR, GLASS, METAL, PLASTER, TRIM
from .meshdata import MeshData
from .plan import Point, area
from .polygons import convex_hull, simplify
from .regions import combine
from .stair_params import StairParams

UP, DOWN = (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)
BOARD = 0.05
GAP = 0.1  # Between the flights of U-shaped stairs.
POLE = 0.07
LANDING = math.radians(50)  # The wedge at the top of a spiral.
BEAM = 0.2
RAIL = (0.05, 0.04)  # Width and height of the handrail.
FENCE = 0.06  # Thickness of a railing in the collision.
INSET = 0.05  # From the side of the steps to the railing.


@dataclass
class Step:
    """A tread. ``outline`` is counter-clockwise and starts with its front edge.

    ``left`` and ``right`` have its open sides, going up. The rest of the outline touches
    the next step.
    """

    outline: list[Point]
    top: float
    left: list[Point] = field(default_factory=list)
    right: list[Point] = field(default_factory=list)
    flight: int = 0


@dataclass
class Stairs:
    steps: list[Step]
    rise: float
    exit: tuple[Point, Point]  # Where they meet the floor above.

    @property
    def outline(self) -> list[list[Point]]:
        """What they stand on."""
        found = combine([[s.outline for s in self.steps]], lambda u: u[0] is not None or None)
        return [shape.points for shape in found.get(True, ())]


def step_count(params: StairParams, rise: float) -> int:
    """How many times one steps up, the last one onto the floor above."""
    return max(3 if params.shape in "LU" else 2, math.ceil(rise / params.riser - 1e-6))


def layout(params: StairParams, rise: float) -> Stairs:
    count = step_count(params, rise)
    w, d = params.width, params.tread
    height = rise / count
    steps: list[Step] = []

    def flight(n, origin, turn, number):
        """Steps from ``origin``, the middle of the front edge, facing ``turn`` radians."""
        s, c = math.sin(turn), math.cos(turn)

        def at(x, y):
            return (origin[0] + x * c - y * s, origin[1] + x * s + y * c)

        for i in range(n):
            y0, y1 = i * d, (i + 1) * d
            a, b, e, f = at(-w / 2, y0), at(w / 2, y0), at(w / 2, y1), at(-w / 2, y1)
            steps.append(Step([a, b, e, f], (len(steps) + 1) * height, [a, f], [b, e], number))
        return at(-w / 2, n * d), at(w / 2, n * d)

    if params.shape == "SPIRAL":
        end = _spiral(params, count, height, steps)
    elif params.shape == "L":
        first = (count - 2) // 2 + (count - 2) % 2
        a, b = flight(first, (0.0, 0.0), 0.0, 0)
        y0, y1 = a[1], a[1] + w
        c, e = (w / 2, y1), (-w / 2, y1)
        # Turning right. The mirror image turns left.
        steps.append(Step([a, b, c, e], (first + 1) * height, [a, e, c], [], 1))
        end = flight(count - 2 - first, (w / 2, (y0 + y1) / 2), -math.pi / 2, 2)
    elif params.shape == "U":
        first = (count - 2) // 2 + (count - 2) % 2
        a, b = flight(first, (0.0, 0.0), 0.0, 0)
        y0, y1 = a[1], a[1] + w
        far = w * 1.5 + GAP
        corners = [a, b, (w / 2 + GAP, y0), (far, y0), (far, y1), (-w / 2, y1)]
        steps.append(Step(corners, (first + 1) * height,
                          [a, (-w / 2, y1), (far, y1), (far, y0)], [b, (w / 2 + GAP, y0)], 1))
        end = flight(count - 2 - first, (w + GAP, y0), math.pi, 2)
    else:
        end = flight(count - 1, (0.0, 0.0), 0.0, 0)
    if params.turn_left and params.shape != "STRAIGHT":
        for step in steps:
            step.outline = _mirrored(step.outline)
            step.left, step.right = [
                [(-x, y) for x, y in side] for side in (step.right, step.left)]
        end = tuple((-x, y) for x, y in end[::-1])
    return Stairs(steps, rise, end)


def _mirrored(outline):
    a, b, *rest = [(-x, y) for x, y in outline]
    return [b, a, *rest[::-1]]


def _spiral(params, count, height, steps):
    """Wedges that turn to the right around a pole."""
    outer, inner = params.width + POLE, POLE
    turn = min(params.tread / (inner + params.width * 0.6), math.tau * 0.8 / (count - 1))
    centre = (outer - params.width / 2, 0.0)

    def at(radius, angle):  # From the left of the pole, clockwise.
        return (centre[0] - radius * math.cos(angle), centre[1] + radius * math.sin(angle))

    for i in range(count - 1):
        a0, a1 = i * turn, (i + 1) * turn
        middle = (a0 + a1) / 2
        front = [at(outer, a0), at(inner, a0)]
        steps.append(Step([*front, at(inner, a1), at(outer, a1), at(outer, middle)],
                          (i + 1) * height, [at(outer, a0), at(outer, middle), at(outer, a1)], [],
                          i))
    last = (count - 1) * turn
    return at(outer, last), at(inner, last)


def opening(stairs: Stairs, params: StairParams, slab: float) -> list[list[Point]]:
    """The outlines to cut from the floor above, whose thickness is ``slab``."""
    if params.shape == "SPIRAL":
        return [_spiral_opening(params, stairs)]
    low = stairs.rise - slab - params.headroom
    tight = [s.outline for s in stairs.steps if s.top > low + 1e-6]
    if params.shape == "U":  # The gap beside the second flight is no use as floor.
        last = [s.outline for s in stairs.steps if s.flight == 2]
        y0, y1 = last[-1][2][1], last[0][0][1]
        x0, x1 = params.width / 2, params.width / 2 + GAP
        gap = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        tight.append(_mirrored(gap) if params.turn_left else gap)
    found = combine([tight], lambda u: u[0] is not None or None)
    return [shape.points for shape in found.get(True, ())]


def _spiral_opening(params, stairs):
    """Round, but for a wedge of floor to step out on."""
    x, y = _pole_centre(params)
    outer = params.width + POLE
    side = 1 if params.turn_left else -1  # The left of the pole is where it starts.

    def angle(p):
        return math.atan2(p[1] - y, (p[0] - x) * side) % math.tau

    last = angle(stairs.steps[-1].outline[2 if params.turn_left else 3])
    after = last + LANDING
    angles = [0.0, *(a for s in stairs.steps for a in sorted(
        angle(p) for p in (s.left if not params.turn_left else s.right)[1:]))]
    if after < math.tau:
        count = max(1, math.ceil((math.tau - after) / 0.2))
        angles = [after + (math.tau - after) * k / count for k in range(count)] + angles
    outline = [(x, y), *((x + outer * math.cos(a) * side, y + outer * math.sin(a))
                         for a in angles)]
    return outline if area(outline) > 0 else outline[::-1]


def _pole_centre(params):
    x = POLE + params.width / 2
    return (-x if params.turn_left else x, 0.0)


def _pole_ring(params, radius=POLE, count=12):
    x, y = _pole_centre(params)
    return [(x + radius * math.cos(i * math.tau / count), y + radius * math.sin(i * math.tau / count))
            for i in range(count)]


def stair_mesh(params: StairParams, rise: float, slab: float, beside=None, beside_top=None
               ) -> MeshData:
    """The whole staircase. Railings leave out what is next to walls.

    ``beside`` tells whether a point is right beside a wall, and ``beside_top`` does so on
    the floor above.
    """
    stairs = layout(params, rise)
    mesh = MeshData()
    beside = beside or (lambda p: False)
    beside_top = beside_top or (lambda p: False)
    if params.build == "SOLID":
        solid_steps(mesh, stairs)
    else:
        _boards(mesh, stairs, params)
    if params.shape == "SPIRAL":
        top = rise + (params.railing_height if params.railing != "NONE" else 0.0)
        _post(mesh, _pole_ring(params), 0.0, top, METAL if params.build != "SOLID" else TRIM)
    if params.railing != "NONE":
        for run in _runs_beside(stairs, params, beside):
            railing(mesh, run, params)
        for run in _runs_above(stairs, params, slab, beside_top):
            railing(mesh, run, params, level=True)
    return mesh


def _runs_beside(stairs: Stairs, params: StairParams, beside) -> list:
    """The railings that go up with the steps."""
    return [run for wanted, side in ((params.railing_left, "left"), (params.railing_right, "right"))
            if wanted for run in side_runs(stairs, params, side, beside)]


def _runs_above(stairs: Stairs, params: StairParams, slab: float, beside) -> list:
    """The railings on the floor above."""
    return [run for hole in (opening(stairs, params, slab) if params.railing_top else ())
            for run in _top_runs(stairs, hole, beside)]


def _wall_face(mesh, a, b, low, high, material, extra=()):
    """An upright face from a to b, seen from its right."""
    if high - low < 1e-6 or math.dist(a, b) < 1e-6:
        return
    outward = (b[1] - a[1], a[0] - b[0], 0.0)
    points = [(*a, low), (*b, low), *((*b, z) for z in extra if low < z < high),
              (*b, high), (*a, high)]
    mesh.face(points, outward, material)


def _key(p):
    return (round(p[0], 4), round(p[1], 4))


def solid_steps(mesh, stairs: Stairs):
    """Steps that reach down to the floor, as one closed block."""
    levels: dict = {}
    for step in stairs.steps:
        for p in step.outline:
            levels.setdefault(_key(p), set()).add(step.top)
    edges = {}
    for step in stairs.steps:
        for a, b in zip(step.outline, step.outline[1:] + step.outline[:1]):
            edges[_key(a), _key(b)] = step
    for step in stairs.steps:
        mesh.face([(*p, step.top) for p in step.outline], UP, FLOOR)
        front = (_key(step.outline[0]), _key(step.outline[1]))
        for a, b in zip(step.outline, step.outline[1:] + step.outline[:1]):
            other = edges.get((_key(b), _key(a)))
            low = other.top if other else 0.0
            if low >= step.top - 1e-6:
                continue
            riser = (_key(a), _key(b)) == front
            up = sorted(z for z in levels[_key(b)] if low < z < step.top)
            down = sorted((z for z in levels[_key(a)] if low < z < step.top), reverse=True)
            points = [(*a, low), (*b, low), *((*b, z) for z in up), (*b, step.top),
                      (*a, step.top), *((*a, z) for z in down)]
            mesh.face(points, (b[1] - a[1], a[0] - b[0], 0.0), TRIM if riser else PLASTER)


def _block(mesh, outline, low, high, top_material, side_material):
    """A closed upright block."""
    mesh.face([(*p, high) for p in outline], UP, top_material)
    mesh.face([(*p, low) for p in outline], DOWN, side_material)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        _wall_face(mesh, a, b, low, high, side_material)


def _post(mesh, outline, low, high, material):
    _block(mesh, outline, low, high, material, material)


def _boards(mesh, stairs: Stairs, params: StairParams):
    thickness = BOARD if params.build == "OPEN" else 2 * BOARD
    for step in stairs.steps:
        _block(mesh, simplify(step.outline), step.top - thickness, step.top, FLOOR, FLOOR)
    if params.build != "OPEN" or params.shape == "SPIRAL":
        return
    flights: dict[int, list[Step]] = {}
    for step in stairs.steps:
        flights.setdefault(step.flight, []).append(step)
    height = stairs.steps[0].top
    for number, steps in flights.items():
        if number == 1:  # The landing, on four legs.
            outline = steps[0].outline
            box = [(f(p[0] for p in outline), g(p[1] for p in outline))
                   for f, g in ((min, min), (max, min), (max, max), (min, max))]
            mid = ((box[0][0] + box[2][0]) / 2, (box[0][1] + box[2][1]) / 2)
            for x, y in box:
                x += math.copysign(0.09, mid[0] - x)
                y += math.copysign(0.09, mid[1] - y)
                _post(mesh, _square((x, y), 0.08), 0.0, steps[0].top - BOARD, TRIM)
            continue
        a, b = steps[0].outline[:2]
        c, e = steps[-1].outline[2:4]
        across = ((b[0] - a[0]) / params.width, (b[1] - a[1]) / params.width)
        start, end = steps[0].top, steps[-1].top
        for p, q, sign in ((a, e, 1), (b, c, -1)):
            p, q = ((k[0] + across[0] * sign * 0.12, k[1] + across[1] * sign * 0.12)
                    for k in (p, q))
            # It touches the back of every step from below.
            _beam(mesh, (*p, start - height - BOARD), (*q, end - BOARD), TRIM)


def _square(p, size):
    h = size / 2
    return [(p[0] - h, p[1] - h), (p[0] + h, p[1] - h), (p[0] + h, p[1] + h), (p[0] - h, p[1] + h)]


def _beam(mesh, start, end, material, width=0.05):
    """A slanted beam below a line, cut off level on the floor."""
    (x0, y0, z0), (x1, y1, z1) = start, end
    length = math.dist((x0, y0), (x1, y1))
    # Its side, as distance along and height.
    side = _above([(0.0, z0 - BEAM), (length, z1 - BEAM), (length, z1), (0.0, z0)], 0.0)
    if len(side) < 3:
        return
    d = ((x1 - x0) / length, (y1 - y0) / length)
    n = (-d[1] * width / 2, d[0] * width / 2)

    def at(u, z, s):
        return (x0 + d[0] * u + n[0] * s, y0 + d[1] * u + n[1] * s, z)

    for s in (1, -1):
        mesh.face([at(u, z, s) for u, z in side], (n[0] * s, n[1] * s, 0.0), material)
    for (u0, z_0), (u1, z_1) in zip(side, side[1:] + side[:1]):
        normal = (d[0] * (z_1 - z_0), d[1] * (z_1 - z_0), u0 - u1)
        mesh.face([at(u0, z_0, 1), at(u0, z_0, -1), at(u1, z_1, -1), at(u1, z_1, 1)], normal,
                  material)


def _above(polygon, low):
    """The part of a polygon above a height."""
    result = []
    for (u0, z0), (u1, z1) in zip(polygon, polygon[1:] + polygon[:1]):
        if z0 >= low:
            result.append((u0, z0))
        if (z0 - low) * (z1 - low) < 0:
            t = (low - z0) / (z1 - z0)
            result.append((u0 + (u1 - u0) * t, low))
    return result


# Railings


def side_runs(stairs: Stairs, params: StairParams, side: str, beside) -> list:
    """The railings along one side. They follow the middle of every step."""
    runs: list[list] = [[]]
    for step in stairs.steps:
        line = getattr(step, side)
        if len(line) < 2:
            if runs[-1]:
                runs.append([])
            continue
        line = _inwards(line, step.outline, INSET)
        if params.shape == "SPIRAL":
            points = line[1:-1]
        elif step.flight == 1:  # The landing.
            points = line
        else:
            points = [_part(line[0], line[1], 0.5)]
        if step is stairs.steps[0]:
            runs[-1].append((_part(line[0], line[1], -0.1), 0.0))
        for p in points:
            runs[-1].append((p, step.top))
        if step is stairs.steps[-1]:
            runs[-1].append((line[-1], stairs.rise))
    return [part for run in runs for part in _free_parts(run, beside)]


def _free_parts(run, beside):
    """The parts of a railing that have no wall beside them."""
    parts: list[list] = [[]]
    for point in run:
        if beside(point[0]):
            if parts[-1]:
                parts.append([])
        elif not parts[-1] or math.dist(parts[-1][-1][0], point[0]) > 0.02:
            parts[-1].append(point)
    return [p for p in parts if len(p) > 1]


def _part(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _inwards(line, outline, distance):
    """Move an open line towards the middle of the step that it borders."""
    x, y = (sum(p[k] for p in outline) / len(outline) for k in (0, 1))
    normals = []
    for a, b in zip(line, line[1:]):
        length = math.dist(a, b)
        n = (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)
        inside = (x - a[0]) * n[0] + (y - a[1]) * n[1]
        normals.append((math.copysign(n[0], n[0] * inside) if inside else n[0],
                        math.copysign(n[1], n[1] * inside) if inside else n[1]))
    return [
        (p[0] + o[0] * distance, p[1] + o[1] * distance)
        for p, o in zip(line, _corner_offsets(normals))
    ]


def _corner_offsets(normals):
    """How far each point of a line moves when its pieces move by one along their normals."""
    offsets = [normals[0]]
    for m, n in zip(normals, normals[1:]):
        scale = 1 / max(0.3, 1 + m[0] * n[0] + m[1] * n[1])
        offsets.append(((m[0] + n[0]) * scale, (m[1] + n[1]) * scale))
    return [*offsets, normals[-1]]


def _top_runs(stairs: Stairs, hole, beside) -> list:
    """The railings on the floor above, around the opening but for the way out."""
    a, b = stairs.exit
    exit_middle = _part(a, b, 0.5)
    if area(hole) < 0:
        hole = hole[::-1]
    n = len(hole)

    def is_exit(i):
        p, q = hole[i], hole[(i + 1) % n]
        length = math.dist(p, q)
        along = ((exit_middle[0] - p[0]) * (q[0] - p[0])
                 + (exit_middle[1] - p[1]) * (q[1] - p[1])) / length
        away = abs((exit_middle[0] - p[0]) * (q[1] - p[1])
                   - (exit_middle[1] - p[1]) * (q[0] - p[0])) / length
        return away < 0.02 and 0 < along < length

    start = next((i for i in range(n) if is_exit(i)), None)
    if start is None:
        return []
    line = [hole[(start + 1 + k) % n] for k in range(n)]
    pieces = list(zip(line, line[1:]))
    # Outside the opening, on the floor.
    normals = [((q[1] - p[1]) / math.dist(p, q), (p[0] - q[0]) / math.dist(p, q))
               for p, q in pieces]
    moved = [(p[0] + o[0] * INSET, p[1] + o[1] * INSET)
             for p, o in zip(line, _corner_offsets(normals))]
    run: list = []
    parts = []
    for p, q in zip(moved, moved[1:]):
        if beside(_part(p, q, 0.5)):
            if len(run) > 1:
                parts.append(run)
            run = []
            continue
        run = run or [(p, stairs.rise)]
        run.append((q, stairs.rise))
    if len(run) > 1:
        parts.append(run)
    return parts


def railing(mesh, run, params: StairParams, level=False):
    """A handrail with what is below it, along points with the height of the floor."""
    points = [p for p, _ in run]
    floors = [z for _, z in run]
    height = params.railing_height
    material = METAL if params.railing == "GLASS" else FLOOR
    tops = [z + height for z in floors]
    strip(mesh, points, [z - RAIL[1] for z in tops], tops, RAIL[0], material)
    if params.railing == "SOLID":
        strip(mesh, points, floors, [z - RAIL[1] for z in tops], 0.08 if level else 0.06, PLASTER)
        return
    ends = {0, len(points) - 1}
    for i, (p, z) in enumerate(run):
        if i in ends or params.railing == "BALUSTERS":
            size = 0.05 if i in ends else 0.025
            _post(mesh, _square(p, size), z, z + height - RAIL[1], material if i in ends else TRIM)
    if params.railing == "GLASS":
        strip(mesh, points, [z + 0.12 for z in floors], [z - 0.12 for z in tops], 0.012, GLASS)
        return
    for (p, z0), (q, z1) in zip(run, run[1:]):  # Long level pieces need more posts.
        if abs(z1 - z0) > 1e-4:
            continue
        count = math.ceil(math.dist(p, q) / 0.14)
        for k in range(1, count):
            _post(mesh, _square(_part(p, q, k / count), 0.025), z0, z0 + height - RAIL[1], TRIM)


def strip(mesh, points, lows, highs, width, material):
    """A closed bar along a line, from ``lows`` to ``highs`` at each point."""
    normals = []
    for a, b in zip(points, points[1:]):
        length = math.dist(a, b)
        normals.append((-(b[1] - a[1]) / length, (b[0] - a[0]) / length))
    offsets = [(x * width / 2, y * width / 2) for x, y in _corner_offsets(normals)]
    rings = []
    for p, o, low, high in zip(points, offsets, lows, highs):
        left, right = (p[0] + o[0], p[1] + o[1]), (p[0] - o[0], p[1] - o[1])
        rings.append([(*right, low), (*right, high), (*left, high), (*left, low)])
    for r, s, n in zip(rings, rings[1:], normals):
        slope = (s[1][2] - r[1][2]) / math.dist(r[1][:2], s[1][:2])
        d = (n[1], -n[0])
        up = (-d[0] * slope, -d[1] * slope, 1.0)
        outs = ((-n[0], -n[1], 0.0), up, (n[0], n[1], 0.0), tuple(-c for c in up))
        for k, out in enumerate(outs):
            j = (k + 1) % 4
            corners = [r[k], r[j], s[j], s[k]]
            if k in (1, 3) and abs(slope) > 1e-6:  # Mitred slopes are not quite flat.
                mesh.face(corners[:3], out, material)
                mesh.face([corners[0], *corners[2:]], out, material)
            else:
                mesh.face(corners, out, material)
    d = (normals[0][1], -normals[0][0])
    mesh.face(rings[0], (-d[0], -d[1], 0.0), material)
    d = (normals[-1][1], -normals[-1][0])
    mesh.face(rings[-1], (d[0], d[1], 0.0), material)


def stair_collision(params: StairParams, rise: float, slab: float | None = None, beside=None,
                    beside_top=None) -> list[MeshData]:
    """Convex pieces: a ramp for each flight, a block for landings and wedges, and closed railings.

    The rest is as for stair_mesh. Without a ``slab`` there is no floor above.
    """
    stairs = layout(params, rise)
    height = stairs.steps[0].top
    flights: dict[int, list[Step]] = {}
    for step in stairs.steps:
        flights.setdefault(step.flight, []).append(step)
    pieces = []
    for number, steps in flights.items():
        if params.shape == "SPIRAL" or number == 1:
            low = 0.0 if params.build == "SOLID" else steps[0].top - 2 * BOARD
            mesh = MeshData()
            _block(mesh, simplify(convex_hull(steps[0].outline)), low, steps[0].top, FLOOR, FLOOR)
        else:
            a, b = steps[0].outline[:2]
            c, e = steps[-1].outline[2:4]
            start, end = steps[0].top - height, steps[-1].top + height
            mesh = MeshData()
            low0, low1 = ((0.0, 0.0) if params.build == "SOLID"
                          else (max(0.0, start - BEAM), end - height - BEAM))
            _ramp(mesh, (a, b, c, e), start, end, low0, low1)
        pieces.append(mesh)
    if params.railing != "NONE":
        runs = _runs_beside(stairs, params, beside or (lambda p: False))
        if slab is not None:
            runs += _runs_above(stairs, params, slab, beside_top or (lambda p: False))
        for run in runs:
            run = _without_middles(run)
            pieces += [_fence(a, b, params.railing_height) for a, b in zip(run, run[1:])]
    return pieces


def _without_middles(run) -> list:
    """Only the points of a railing where its direction or its slope changes."""
    points = [(*p, z) for p, z in run]
    kept = points[:1]
    for p, q in zip(points[1:], points[2:]):
        whole = math.dist(kept[-1], q)
        t = math.dist(kept[-1], p) / whole
        if math.dist(p, tuple(a + (b - a) * t for a, b in zip(kept[-1], q))) > 5e-3:
            kept.append(p)
    return [(p[:2], p[2]) for p in (*kept, points[-1])]


def _fence(start, end, height: float) -> MeshData:
    """A closed plate from the floor to the handrail."""
    (p, z0), (q, z1) = start, end
    length = math.dist(p, q)
    d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
    n = (-d[1] * FENCE / 2, d[0] * FENCE / 2)
    side = [(p, z0), (q, z1), (q, z1 + height), (p, z0 + height)]
    faces = [[(x + n[0] * s, y + n[1] * s, z) for (x, y), z in side] for s in (1, -1)]
    mesh = MeshData()
    for face, s in zip(faces, (1, -1)):
        mesh.face(face, (n[0] * s, n[1] * s, 0.0), FLOOR)
    slope = (z1 - z0) / length
    outs = ((d[0] * slope, d[1] * slope, -1.0), (*d, 0.0), (-d[0] * slope, -d[1] * slope, 1.0),
            (-d[0], -d[1], 0.0))
    for k, out in enumerate(outs):
        j = (k + 1) % 4
        mesh.face([faces[0][k], faces[0][j], faces[1][j], faces[1][k]], out, FLOOR)
    return mesh


def _ramp(mesh, corners, start, end, low0, low1):
    a, b, c, e = corners
    top = [(*a, start), (*b, start), (*c, end), (*e, end)]
    low = [(*a, low0), (*b, low0), (*c, low1), (*e, low1)]
    flat = start - low0 < 1e-6
    n = (c[0] - b[0], c[1] - b[1])
    length = math.hypot(*n)
    mesh.face(top, (-n[0] / length * (end - start) / length, -n[1] / length * (end - start) / length,
                    1.0), FLOOR)
    mesh.face(low, (n[0] * (low1 - low0) / length**2, n[1] * (low1 - low0) / length**2, -1.0), FLOOR)
    for i, j in ((0, 1), (1, 2), (2, 3), (3, 0)):
        points = [low[i], low[j], top[j], top[i]]
        points = [p for k, p in enumerate(points) if math.dist(p, points[k - 1]) > 1e-6]
        if len(points) > 2 and not (flat and (i, j) == (0, 1)):
            p, q = corners[i], corners[j]
            mesh.face(points, (q[1] - p[1], p[0] - q[0], 0.0), FLOOR)
