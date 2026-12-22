"""Turns ``HouseParams`` into meshes. No ``bpy``, so it runs and tests anywhere.

The house stands on z = 0, centred on the origin, with the door facing -Y. The
roof ridge runs along X, so the gables are the two X walls.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .meshdata import MeshData, Vec, add, cross, scale
from .params import OPENING_MARGIN, HouseParams

WALL, ROOF, TRIM, GLASS, DOOR, STONE = "Wall", "Roof", "Trim", "Glass", "Door", "Stone"
MATERIALS = (WALL, ROOF, TRIM, GLASS, DOOR, STONE)
LOD_COUNT = 3

RECESS = 0.12  # Wall face to window or door frame.
FRAME = 0.07  # Visible frame width.
PANE_RECESS = 0.04  # Frame to glass or door leaf.
BAR = 0.04  # Glazing bar width.
SILL_OUT, SILL_HEIGHT = 0.08, 0.06
LEDGE = 0.1  # Foundation past the wall face.
STEP_RISE, STEP_RUN = 0.2, 0.3
CHIMNEY_SIZE = 0.7
CHIMNEY_ABOVE_RIDGE = 0.7


@dataclass(frozen=True)
class Opening:
    """A door or window, in metres along and up its wall."""

    kind: str
    u0: float
    u1: float
    z0: float
    z1: float


@dataclass(frozen=True)
class Facade:
    """One outside wall. ``u`` runs left to right as seen from outside."""

    name: str
    normal: Vec
    length: float
    distance: float  # From the house centre to the wall face.

    def at(self, u: float, z: float, inset: float = 0.0) -> Vec:
        along = cross((0.0, 0.0, 1.0), self.normal)
        p = add(
            scale(along, u - self.length / 2),
            scale(self.normal, self.distance - inset),
        )
        return (p[0], p[1], z)

    def direction(self, du: float, dz: float) -> Vec:
        along = cross((0.0, 0.0, 1.0), self.normal)
        return add(scale(along, du), (0.0, 0.0, dz))


def facades(p: HouseParams) -> list[Facade]:
    return [
        Facade("front", (0.0, -1.0, 0.0), p.width, p.depth / 2),
        Facade("right", (1.0, 0.0, 0.0), p.depth, p.width / 2),
        Facade("back", (0.0, 1.0, 0.0), p.width, p.depth / 2),
        Facade("left", (-1.0, 0.0, 0.0), p.depth, p.width / 2),
    ]


def openings(p: HouseParams, facade: Facade) -> list[Opening]:
    """Split the wall into equal bays: a window in each, with one door in front."""
    has_door = facade.name == "front"
    widest = max(p.window_width, p.door_width) if has_door else p.window_width
    most = int((facade.length + 1e-6) // (widest + 2 * OPENING_MARGIN))
    bays = min(most, max(1, round(facade.length / p.window_spacing)))
    if bays < 1:  # Too narrow for a window, but validation leaves room for a door.
        bays = 1
    bay = facade.length / bays
    windows_fit = bay >= p.window_width + 2 * OPENING_MARGIN - 1e-6

    result = []
    for floor in range(p.floors):
        base = p.foundation_height + floor * p.storey_height
        head = base + p.door_height
        for i in range(bays):
            centre = (i + 0.5) * bay
            if has_door and floor == 0 and i == bays // 2:
                half = p.door_width / 2
                result.append(Opening("door", centre - half, centre + half, base, head))
            elif windows_fit:
                half = p.window_width / 2
                sill = head - p.window_height
                result.append(Opening("window", centre - half, centre + half, sill, head))
    return result


def build_lod(p: HouseParams, lod: int) -> MeshData:
    """LOD0 has full detail, LOD1 has flat windows, LOD2 is only the silhouette."""
    p.validate()
    mesh = MeshData()
    _walls(mesh, p, lod)
    _roof(mesh, p)
    if lod < 2:
        _foundation(mesh, p)
    if lod == 0:
        _steps(mesh, p)
    if p.chimney:
        _chimney(mesh, p, cap=lod == 0)
    return mesh


def build_collision(p: HouseParams) -> list[MeshData]:
    """Convex pieces: the body of the house, and a ramp in place of the steps."""
    p.validate()
    x, y = p.width / 2, p.depth / 2
    body = _prism(
        [(-y, 0.0), (y, 0.0), (y, p.wall_top), (0.0, p.wall_top + y * p.roof_slope),
         (-y, p.wall_top)],
        -x, x,
    )
    door = _door(p)
    run = _step_count(p) * STEP_RUN
    left, right = door.u0 - x - OPENING_MARGIN, door.u1 - x + OPENING_MARGIN
    ramp = _prism(
        [(-y, 0.0), (-y, p.foundation_height), (-y - LEDGE, p.foundation_height),
         (-y - LEDGE - run, 0.0)],
        left, right,
    )
    return [body, ramp]


def _door(p: HouseParams) -> Opening:
    return next(o for o in openings(p, facades(p)[0]) if o.kind == "door")


def _step_count(p: HouseParams) -> int:
    return max(1, math.ceil(p.foundation_height / STEP_RISE - 1e-6))


def _walls(mesh, p, lod):
    walls = [(f, openings(p, f) if lod < 2 else []) for f in facades(p)]
    base = p.foundation_height if lod < 2 else 0.0
    # Every wall is cut at the same heights, so the edges match at the corners.
    zs = {base, p.wall_top} | {z for _, holes in walls for o in holes for z in (o.z0, o.z1)}
    zs = sorted({round(z, 6) for z in zs})
    for facade, holes in walls:
        _wall(mesh, p, facade, holes, zs, detailed=lod == 0)


def _wall(mesh, p, facade, holes, zs, detailed):
    # One grid for the whole wall, so openings never leave T-junctions.
    us = sorted({0.0, facade.length} | {round(u, 6) for o in holes for u in (o.u0, o.u1)})
    island = mesh.new_island()
    for u0, u1 in zip(us, us[1:]):
        for z0, z1 in zip(zs, zs[1:]):
            u, z = (u0 + u1) / 2, (z0 + z1) / 2
            hole = next((o for o in holes if o.u0 < u < o.u1 and o.z0 < z < o.z1), None)
            if hole and detailed:
                continue
            material = WALL
            if hole:
                material = GLASS if hole.kind == "window" else DOOR
            corners = [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]
            mesh.face([facade.at(*c) for c in corners], facade.normal, material, island)

    if facade.normal[0]:  # Gable: a fan that reuses every vertex along the wall top.
        apex = facade.at(facade.length / 2, p.wall_top + facade.length / 2 * p.roof_slope)
        for u0, u1 in zip(us, us[1:]):
            points = [facade.at(u0, p.wall_top), facade.at(u1, p.wall_top), apex]
            mesh.face(points, facade.normal, WALL, island)

    if detailed:
        for hole in holes:
            _opening(mesh, facade, hole)


def _reveal(mesh, facade, rect, inset0, inset1, material):
    """The four faces lining an opening between two depths."""
    u0, u1, z0, z1 = rect
    for (a, b), inward in (
        (((u0, z0), (u0, z1)), (1, 0)),
        (((u1, z0), (u1, z1)), (-1, 0)),
        (((u0, z0), (u1, z0)), (0, 1)),
        (((u0, z1), (u1, z1)), (0, -1)),
    ):
        points = [facade.at(*a, inset0), facade.at(*b, inset0),
                  facade.at(*b, inset1), facade.at(*a, inset1)]
        mesh.face(points, facade.direction(*inward), material)


def _opening(mesh, facade, o):
    window = o.kind == "window"
    outer = (o.u0, o.u1, o.z0, o.z1)
    # A door frame has no bottom rail.
    inner = (o.u0 + FRAME, o.u1 - FRAME, o.z0 + (FRAME if window else 0.0), o.z1 - FRAME)
    pane = RECESS + PANE_RECESS

    _reveal(mesh, facade, outer, 0.0, RECESS, WALL)
    _reveal(mesh, facade, inner, RECESS, pane, TRIM)

    def ring(r):
        u0, u1, z0, z1 = r
        return [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]

    island = mesh.new_island()
    a, b = ring(outer), ring(inner)
    for i in range(4):
        if i == 0 and not window:
            continue
        j = (i + 1) % 4
        points = [facade.at(*c, RECESS) for c in (a[i], a[j], b[j], b[i])]
        mesh.face(points, facade.normal, TRIM, island)
    points = [facade.at(*c, pane) for c in b]
    mesh.face(points, facade.normal, GLASS if window else DOOR)

    if window:
        u, z = (inner[0] + inner[1]) / 2, (inner[2] + inner[3]) / 2
        h = BAR / 2
        front = RECESS + PANE_RECESS / 2
        _slab(mesh, facade, (u - h, u + h, inner[2], inner[3]), front, pane, TRIM, "ends")
        # The cross bar stops at the upright, so no two faces share a plane.
        _slab(mesh, facade, (inner[0], u - h, z - h, z + h), front, pane, TRIM, "sides")
        _slab(mesh, facade, (u + h, inner[1], z - h, z + h), front, pane, TRIM, "sides")
        sill = (o.u0 - 0.05, o.u1 + 0.05, o.z0 - SILL_HEIGHT, o.z0)
        _slab(mesh, facade, sill, -SILL_OUT, 0.0, TRIM)


def _slab(mesh, facade, rect, front, back, material, hidden=""):
    """A box standing on a wall plane, without its back or any hidden edges."""
    u0, u1, z0, z1 = rect
    corners = [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]
    mesh.face([facade.at(*c, front) for c in corners], facade.normal, material)
    edges = []
    if hidden != "ends":
        edges += [((u0, z0), (u1, z0), (0, -1)), ((u0, z1), (u1, z1), (0, 1))]
    if hidden != "sides":
        edges += [((u0, z0), (u0, z1), (-1, 0)), ((u1, z0), (u1, z1), (1, 0))]
    for a, b, out in edges:
        points = [facade.at(*a, front), facade.at(*b, front),
                  facade.at(*b, back), facade.at(*a, back)]
        mesh.face(points, facade.direction(*out), material)


def _roof(mesh, p):
    """A closed slab whose underside touches the tops of the walls."""
    x = p.width / 2 + p.roof_overhang
    y = p.depth / 2 + p.roof_overhang
    ridge = p.wall_top + p.depth / 2 * p.roof_slope
    eave = p.wall_top - p.roof_overhang * p.roof_slope
    t = p.roof_thickness
    for s in (-1, 1):
        def strip(y0, z0, y1, z1):
            return [(-x, s * y0, z0), (x, s * y0, z0), (x, s * y1, z1), (-x, s * y1, z1)]

        mesh.face(strip(y, eave + t, 0, ridge + t), (0, 0, 1), ROOF)
        mesh.face(strip(y, eave, 0, ridge), (0, 0, -1), TRIM)
        mesh.face(strip(y, eave, y, eave + t), (0, s, 0), TRIM)
        for e in (-x, x):
            points = [(e, s * y, eave), (e, 0, ridge), (e, 0, ridge + t), (e, s * y, eave + t)]
            mesh.face(points, (e, 0, 0), TRIM)


def _foundation(mesh, p):
    x, y, h = p.width / 2, p.depth / 2, p.foundation_height
    big = [(-x - LEDGE, -y - LEDGE), (x + LEDGE, -y - LEDGE),
           (x + LEDGE, y + LEDGE), (-x - LEDGE, y + LEDGE)]
    small = [(-x, -y), (x, -y), (x, y), (-x, y)]
    ledge = mesh.new_island()
    for i in range(4):
        j = (i + 1) % 4
        a, b = big[i], big[j]
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0.0)
        mesh.face([(*a, 0.0), (*b, 0.0), (*b, h), (*a, h)], mid, STONE)
        mesh.face([(*a, h), (*b, h), (*small[j], h), (*small[i], h)], (0, 0, 1), STONE, ledge)


def _steps(mesh, p):
    door = _door(p)
    count = _step_count(p)
    x0 = door.u0 - p.width / 2 - OPENING_MARGIN
    x1 = door.u1 - p.width / 2 + OPENING_MARGIN
    y = -p.depth / 2 - LEDGE
    for i in range(count):  # From the door down. Each step runs to the ground.
        top = p.foundation_height * (count - i) / count
        mesh.box((x0, y - STEP_RUN, 0.0), (x1, y, top), STONE, skip=("-z", "+y"))
        y -= STEP_RUN


def _chimney(mesh, p, cap):
    x, y, h = p.width * 0.25, p.depth * 0.2, CHIMNEY_SIZE / 2
    ridge = p.wall_top + p.depth / 2 * p.roof_slope + p.roof_thickness
    top = ridge + CHIMNEY_ABOVE_RIDGE
    # Start just inside the roof slab, on its lower side.
    bottom = ridge - (y + h) * p.roof_slope - p.roof_thickness / 2
    if not cap:
        mesh.box((x - h, y - h, bottom), (x + h, y + h, top), STONE, skip=("-z",))
        return
    lip = 0.06
    mesh.box((x - h, y - h, bottom), (x + h, y + h, top - 0.15), STONE, skip=("-z", "+z"))
    mesh.box((x - h - lip, y - h - lip, top - 0.15), (x + h + lip, y + h + lip, top), STONE)


def _prism(profile, x0, x1):
    """Extrude a convex (y, z) outline along X into a closed solid."""
    mesh = MeshData()
    cy = sum(y for y, _ in profile) / len(profile)
    cz = sum(z for _, z in profile) / len(profile)
    for x in (x0, x1):
        mesh.face([(x, y, z) for y, z in profile], (x - (x0 + x1) / 2, 0, 0), WALL)
    for (ya, za), (yb, zb) in zip(profile, profile[1:] + profile[:1]):
        points = [(x0, ya, za), (x1, ya, za), (x1, yb, zb), (x0, yb, zb)]
        mesh.face(points, (0, (ya + yb) / 2 - cy, (za + zb) / 2 - cz), WALL)
    return mesh
