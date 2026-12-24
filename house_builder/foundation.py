"""What the ground floor stands on, and steps up to it. No ``bpy``."""

from __future__ import annotations

import math

from .exterior_params import StepParams
from .materials import FLOOR, STEPS, TRIM, choice
from .meshdata import MeshData
from .plan import Point, contains
from .regions import Shape, combine, spread
from .solids import UP, rectangle, square
from .stair_params import StairParams
from .stairs import layout as stair_layout
from .stairs import railing, side_runs, solid_steps, stair_collision
from .supports import pillar_rows

PIER = 0.35
SMALLEST_STEP = 0.02
DOOR_LANDING = StepParams(landing=1.0)


def add_base(mesh: MeshData, points, open_sides, ledge: float, top: float, ground: float,
             material: str, back=None) -> None:
    """A closed base down to the ground, with a ledge along its open sides.

    ``back`` is how far each side stays away from what it stands against.
    """
    if top - ground < 1e-3:
        return
    back = back or [0.0] * len(points)
    inner, outline, numbers = spread(
        points, [0.0 if o else -b for o, b in zip(open_sides, back)],
        [ledge if o else -b for o, b in zip(open_sides, back)])
    rim = mesh.new_island()
    n = len(outline)
    for k, i in enumerate(numbers):
        if i is not None and not open_sides[i]:
            continue
        a, b = outline[k], outline[(k + 1) % n]
        if math.dist(a, b) < 1e-5:
            continue
        mesh.face([(*a, ground), (*b, ground), (*b, top), (*a, top)],
                  (b[1] - a[1], a[0] - b[0], 0.0), material)
        c, d = inner[(k + 1) % n], inner[k]
        corners = [p for p, q in zip((a, b, c, d), (d, a, b, c)) if math.dist(p, q) > 1e-5]
        if ledge > 1e-4 and len(corners) > 2:
            mesh.face([(*p, top) for p in corners], UP, material, rim)


def pier_places(points, open_sides, spacing: float) -> list[Point]:
    """Along the outer edges, and on a grid between them."""
    shape = Shape(points, [(None, None)] * len(points))
    result = [p for row in pillar_rows(shape, [0.0] * len(points), open_sides, PIER, spacing)
              for p, stands in row if stands]
    (x0, x1), (y0, y1) = ((min(c), max(c)) for c in zip(*points))
    counts = [max(1, math.ceil((b - a) / spacing - 1e-6)) for a, b in ((x0, x1), (y0, y1))]
    for i in range(1, counts[0]):
        for j in range(1, counts[1]):
            p = (x0 + (x1 - x0) * i / counts[0], y0 + (y1 - y0) * j / counts[1])
            corners = square(p, PIER)
            if all(contains(points, c) for c in corners):
                if all(math.dist(p, q) > spacing / 2 for q in result):
                    result.append(p)
    return result


def add_piers(mesh: MeshData, points, open_sides, spacing, top, ground, material) -> None:
    if top - ground < 1e-3:
        return
    for p in pier_places(points, open_sides, spacing):
        outline = square(p, PIER)
        for a, b in zip(outline, outline[1:] + outline[:1]):
            mesh.face([(*a, ground), (*b, ground), (*b, top), (*a, top)],
                      (b[1] - a[1], a[0] - b[0], 0.0), material)


# Steps. They stand in front of an edge: the origin is on the edge, and +Y goes into the house.


def step_stairs(params: StepParams, drop: float):
    """The flight as a staircase, or None where one step up is enough."""
    if drop <= max(params.riser, 0.05) + 1e-6:
        return None
    stairs = StairParams(
        width=params.width, tread=params.tread, riser=params.riser, railing=params.railing,
        railing_height=params.railing_height, railing_top=False)
    return stairs, stair_layout(stairs, drop)


def steps_reach(params: StepParams, drop: float) -> float:
    """How far steps stand out."""
    found = step_stairs(params, drop)
    return params.landing + (len(found[1].steps) * params.tread if found else 0.0)


def steps_mesh(params: StepParams, drop: float) -> MeshData:
    """Steps down by ``drop`` from z = 0."""
    mesh = MeshData()
    material = choice(STEPS, params.material)
    found = step_stairs(params, drop)
    if found:
        stairs, flight = found
        solid_steps(mesh, flight)
        mesh.materials = [material] * len(mesh.materials)
        if params.railing != "NONE":
            for side in ("left", "right"):
                for run in side_runs(flight, stairs, side, lambda p: False):
                    railing(mesh, run, stairs)
            mesh.paint({FLOOR: TRIM})  # Handrails.
        mesh.move((0.0, -steps_reach(params, drop), -drop))
    if params.landing > 0 and drop > SMALLEST_STEP:
        _landing(mesh, params, drop, material)
    return mesh


def _landing(mesh, params, drop, material):
    outline = rectangle((0.0, 0.0), (1.0, 0.0), -params.width / 2, params.width / 2,
                        -params.landing, 0.0)
    mesh.face([(*p, 0.0) for p in outline], UP, material)
    for a, b in zip(outline, outline[1:] + outline[:1]):
        if a[1] == b[1] == 0.0:
            continue  # Against the house.
        mesh.face([(*a, -drop), (*b, -drop), (*b, 0.0), (*a, 0.0)],
                  (b[1] - a[1], a[0] - b[0], 0.0), material)


def steps_collision(params: StepParams, drop: float) -> list[MeshData]:
    pieces = []
    found = step_stairs(params, drop)
    if found:
        for piece in stair_collision(found[0], drop):
            piece.move((0.0, -steps_reach(params, drop), -drop))
            pieces.append(piece)
    if params.landing > 0 and drop > SMALLEST_STEP:
        block = MeshData()
        half = params.width / 2
        block.box((-half, -params.landing, -drop), (half, 0.0, 0.0), STEPS)
        pieces.append(block)
    return pieces


def add_turned(mesh: MeshData, other: MeshData, point: Point, inwards: Point) -> None:
    """Add a mesh that was made around the origin, with its +Y along ``inwards``."""
    c, s = inwards[1], -inwards[0]

    def turn(p):
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)

    for i in range(len(other.faces)):
        n = other.normal(i)
        points = [(*(q + o for q, o in zip(turn(p), point)), p[2]) for p in other.points(i)]
        mesh.face(points, (*turn(n), n[2]), other.materials[i])


def union(polygons) -> list[Shape]:
    """The outlines of everything together."""
    return combine([polygons], lambda u: u[0] is not None or None).get(True, [])
