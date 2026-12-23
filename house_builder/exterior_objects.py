"""The Blender objects outside a house: porches, steps, roof vents and fireplaces.

Each is an object on the plan of its storey, with settings of its own. They hold on to
what they stand against: steps to the edge of a porch or a wall, a fireplace to its wall
and vents and dormers to the roof. The object of a dormer is its windows. Its walls and roof are
parts of the storey.
"""

from __future__ import annotations

import json
import math

import bpy

from .exterior_params import DormerParams, FireplaceParams, PorchParams, StepParams, VentParams
from .dormers import Dormer, windows_mesh
from .fixtures import (
    chimney_boxes, chimney_inside, chimney_outside, fireplace_boxes, fireplace_mesh, vent_mesh,
)
from .foundation import add_turned, steps_collision, steps_mesh
from .meshdata import MeshData
from .meshes import (
    ROLE_KEY, add_surface, fingerprint, is_current, new_mesh, remember, remove, smooth, swap_mesh,
    with_role,
)
from .openings import Opening
from .opening_params import OpeningParams
from .plan import Layout, contains, segment_position
from .porch import Site, decks, join, nearest_edge, turn_to
from .properties import write_params
from .solids import prism
from .stair_objects import place_of, put
from .state import paused

ROLE = "EXTERIOR"
HULL_ROLE = "COLLISION_EXTERIOR"
KIND_KEY = "house_builder_kind"
OUTLINE_KEY = "house_builder_outline"
PROBLEM_KEY = "house_builder_problem"
COUNT_KEY = "house_builder_fixtures"
PARAMS = {"PORCH": PorchParams, "STEPS": StepParams, "VENT": VentParams,
          "FIREPLACE": FireplaceParams, "DORMER": DormerParams}
COVERED_KEY = "house_builder_covered"  # Whether a roof section is over a porch.
LABELS = {"PORCH": "Porch", "STEPS": "Entry", "VENT": "Vent", "FIREPLACE": "Fireplace",
          "DORMER": "Dormer"}
ON_ROOF = ("VENT", "DORMER")
REACH = 0.75  # Steps this close to an edge stand against it.
WALL_REACH = 0.35
AROUND_CHIMNEY = 2.0


def group_of(owner, kind: str):
    """The settings of one kind that an object has, or a scene for new ones."""
    return getattr(owner, f"house_builder_{kind.lower()}")


def find_fixture(obj) -> bpy.types.Object | None:
    return obj if obj and obj.get(ROLE_KEY) == ROLE else None


def objects_of(storey, kind: str | None = None) -> list[bpy.types.Object]:
    return [o for o in with_role(storey, ROLE) if kind in (None, o[KIND_KEY])]


def read(obj):
    return group_of(obj, obj[KIND_KEY]).read()


def create(storey, source, kind: str, params, point=(0.0, 0.0), angle=0.0, outline=None):
    """Add one. The next rebuild gives it a mesh."""
    label = f"{storey.name}_{LABELS[kind]}"
    obj = bpy.data.objects.new(label, bpy.data.meshes.new(label))
    obj[ROLE_KEY], obj[KIND_KEY] = ROLE, kind
    obj.parent = source
    obj.lock_location = obj.lock_rotation = obj.lock_scale = (True, True, True)
    storey.objects.link(obj)
    with paused():
        write_params(group_of(obj, kind), params)
    if outline:
        set_outline(obj, outline)
    put(obj, point, angle)
    return obj


def outline_of(obj) -> list[tuple[float, float]]:
    return [tuple(p) for p in json.loads(obj[OUTLINE_KEY])]


def set_outline(obj, outline) -> None:
    obj[OUTLINE_KEY] = json.dumps([[round(c, 5) for c in p] for p in outline])


def outlines(storey) -> list:
    return [outline_of(o) for o in objects_of(storey, "PORCH")]


def add_porch(storey, source, params, outline):
    """Add a porch. Those that it touches become one with it."""
    for old in objects_of(storey, "PORCH"):
        joined = join([outline, outline_of(old)])
        if len(joined) == 1:
            outline = joined[0]
            remove(old)
    return create(storey, source, "PORCH", params, outline=outline)


def snapshot(storey) -> list:
    return [(o[KIND_KEY], read(o), *place_of(o),
             outline_of(o) if o[KIND_KEY] == "PORCH" else None) for o in objects_of(storey)]


def restore(storey, source, saved) -> None:
    if snapshot(storey) == saved:
        return
    for obj in objects_of(storey):
        remove(obj)
    for entry in saved:
        create(storey, source, *entry)


def lost_some(storey, source) -> bool:
    """Whether some were deleted by hand since the last rebuild."""
    return len(objects_of(storey)) < source.get(COUNT_KEY, 0)


def note_count(storey, source) -> None:
    source[COUNT_KEY] = len(objects_of(storey))


# Following walls that move


def carried(edit, saved) -> list:
    """A snapshot, with what stands at a wall moved along with it."""
    def carry(point, angle=0.0):
        index = _wall_near(edit, point)
        front = (math.sin(angle), -math.cos(angle))
        moved = edit.carry([Opening(OpeningParams(), point, front)], [index])[0]
        return moved.point, math.atan2(moved.front[0], -moved.front[1])

    result = []
    for kind, params, point, angle, outline in saved:
        if kind == "PORCH":
            outline = [carry(p)[0] for p in outline]
        elif kind not in ON_ROOF:
            point, angle = carry(point, angle)
        result.append((kind, params, point, angle, outline))
    return result


def _wall_near(edit, point) -> int | None:
    """The wall that a point is on. One that moves comes first."""
    best = None
    for i, wall in enumerate(edit.plan.walls):
        a, b = edit.plan.ends(wall)
        along, away = segment_position(point, a, b)
        if away > wall.thickness / 2 + 0.1 or not -0.2 < along < math.dist(a, b) + 0.2:
            continue
        rank = (edit.ends[i] == (a, b), away)
        if best is None or rank < best[0]:
            best = (rank, i)
    return best and best[1]


def move_to(storey, places) -> None:
    """Put the objects of a storey where a snapshot has them."""
    for obj, (_, _, point, angle, outline) in zip(objects_of(storey), places):
        put(obj, point, angle)
        if outline:
            set_outline(obj, outline)


# Porches and steps


def against(found, houses, point, width: float, reach: float = REACH):
    """Where steps go: the closest edge of a porch, or else of the house."""
    hit = nearest_edge(found, point, reach)
    if hit:
        p, q, along = hit
        length = math.dist(p, q)
        along = length / 2 if length < width else min(max(along, width / 2), length - width / 2)
    else:
        best = None
        for outline in houses:
            for p, q in zip(outline, outline[1:] + outline[:1]):
                along, away = segment_position(point, p, q)
                if away < reach and 0 <= along <= math.dist(p, q):
                    if best is None or away < best[0]:
                        best = (away, p, q, along)
        if best is None:
            return None
        _, p, q, along = best
        length = math.dist(p, q)
    d = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
    return (p[0] + d[0] * along, p[1] + d[1] * along), turn_to((-d[1], d[0]))


def place_steps(storey, site: Site) -> None:
    """Stand all steps against their edges, and tell the site about them."""
    found = [deck for outline in outlines(storey) for deck in decks(outline, site)]
    site.steps = []
    for obj in objects_of(storey, "STEPS"):
        width = read(obj).width
        place = against(found, site.house, place_of(obj)[0], width)
        if place:
            put(obj, *place)
        site.steps.append((place_of(obj)[0], width))


def dress(obj, data: MeshData, texture_size: float) -> None:
    key = fingerprint(data, texture_size)
    if is_current(obj, key, data):
        return
    mesh = new_mesh(obj.name, data)
    add_surface(mesh, data, texture_size)
    smooth(mesh)
    swap_mesh(obj, mesh)
    remember(obj, key)


def sync_steps(storey, drop: float, texture_size: float):
    """Give the steps their meshes. Returns their collision, by the name of the object."""
    hulls = []
    for obj in objects_of(storey, "STEPS"):
        params = read(obj)
        dress(obj, steps_mesh(params, drop), texture_size)
        hulls += [(obj.name, _turned(piece, *place_of(obj)))
                  for piece in steps_collision(params, drop)]
    return hulls


def _turned(data: MeshData, point, angle) -> MeshData:
    result = MeshData()
    add_turned(result, data, point, (-math.sin(angle), math.cos(angle)))
    return result


# Fireplaces and vents


class Roofs:
    """Finds the roof above a point, over all storeys of a building."""

    def __init__(self, meshes):
        """``meshes`` are pairs of a mesh and how high its storey is."""
        self.faces = []
        for mesh, level in meshes:
            points = [v.co for v in mesh.vertices]
            for face in mesh.polygons:
                if face.normal.z > 0.05:
                    corners = [points[i] for i in face.vertices]
                    self.faces.append((
                        [c.xy[:] for c in corners], face.normal.copy(), corners[0].copy(), level))

    def at(self, p):
        """Height and direction of the roof, or None."""
        best = None
        for outline, normal, corner, level in self.faces:
            if contains(outline, p):
                z = corner.z + level - (
                    (p[0] - corner.x) * normal.x + (p[1] - corner.y) * normal.y) / normal.z
                if best is None or z > best[0]:
                    best = (z, normal)
        return best

    def highest(self, p, reach: float) -> float | None:
        heights = []
        for share in (0.0, 0.5, 1.0):
            for k in range(8 if share else 1):
                angle = math.tau * k / 8
                found = self.at((p[0] + math.cos(angle) * reach * share,
                                 p[1] + math.sin(angle) * reach * share))
                if found:
                    heights.append(found[0])
        return max(heights, default=None)


def wall_spot(layout: Layout, point, reach: float = WALL_REACH):
    """The inside of the closest wall: wall and side, metres along, place and angle."""
    best = None
    for i, wall in enumerate(layout.plan.walls):
        a, b = layout.plan.ends(wall)
        along, away = segment_position(point, a, b)
        if away > wall.thickness / 2 + reach or not 0 <= along <= math.dist(a, b):
            continue
        d = layout.direction((i, 0))
        left = (point[0] - a[0]) * -d[1] + (point[1] - a[1]) * d[0]
        side = 0 if left >= 0 else 1
        if not layout.is_inside((i, side)):
            side = 1 - side
        if layout.is_inside((i, side)) and (best is None or away < best[0]):
            best = (away, i, side, along)
    if best is None:
        return None
    _, i, side, along = best
    a = layout.plan.ends(layout.plan.walls[i])[0]
    d = layout.direction((i, 0))
    s = 1 if side == 0 else -1
    n = (-d[1] * s, d[0] * s)
    half = layout.plan.walls[i].thickness / 2
    place = (a[0] + d[0] * along + n[0] * half, a[1] + d[1] * along + n[1] * half)
    return i, side, along, place, turn_to(n)


def wall_problem(layout: Layout, placed, params, wall: int, along: float) -> str:
    """Why a fireplace can't stand here, or nothing."""
    half = params.width / 2
    if any(p and p.wall == wall and not p.problem and abs(p.centre - along)
           < half + p.params.width / 2 for p in placed):
        return "A door or window is in the way"
    if not half - 0.01 <= along <= layout.plan.length(layout.plan.walls[wall]) - half + 0.01:
        return "The wall is too short here"
    return ""


def sync_fireplaces(storey, layout: Layout, placed, ceiling: float, level: float, roofs: Roofs,
                    ground, texture_size: float):
    """Dress the fireplaces. Returns their chimneys as one mesh, and all collision."""
    chimneys, hulls = MeshData(), []
    for obj in objects_of(storey, "FIREPLACE"):
        params = read(obj)
        spot = wall_spot(layout, place_of(obj)[0])
        thickness, outside = 0.15, False
        obj[PROBLEM_KEY] = "Its wall is gone"
        if spot:
            wall, side, along, *place = spot
            put(obj, *place)
            obj[PROBLEM_KEY] = wall_problem(layout, placed, params, wall, along)
            thickness = layout.plan.walls[wall].thickness
            outside = params.chimney == "OUTSIDE" and not layout.is_inside((wall, 1 - side))
        dress(obj, fireplace_mesh(params, ceiling), texture_size)
        boxes = fireplace_boxes(params, ceiling)
        point, angle = place_of(obj)
        if params.chimney != "NONE":
            middle = -thickness - params.chimney_depth / 2 if outside else params.depth / 2
            above = (point[0] - math.sin(angle) * middle, point[1] + math.cos(angle) * middle)
            top = roofs.highest(above, AROUND_CHIMNEY)
            top = (ceiling + 0.3 if top is None else top - level) + params.chimney_extra
            low = ground(above)
            made = (chimney_outside(params, thickness, low, top) if outside
                    else chimney_inside(params, ceiling, top))
            add_turned(chimneys, made, point, (-math.sin(angle), math.cos(angle)))
            boxes += chimney_boxes(params, thickness, ceiling, low, top, outside)
        hulls += [(obj.name, _turned(prism(*box), point, angle)) for box in boxes]
    return chimneys, hulls


def dormers_of(storey) -> list[Dormer]:
    return [Dormer(read(o), place_of(o)[0]) for o in objects_of(storey, "DORMER")]


def sync_dormers(storey, dormers: list[Dormer], hide: bool, texture_size: float) -> None:
    """Give each its windows, where building the roof has put it."""
    for obj, dormer in zip(objects_of(storey, "DORMER"), dormers):
        obj.hide_viewport = hide
        obj[PROBLEM_KEY] = dormer.problem
        put(obj, dormer.point, turn_to(dormer.uphill))
        obj.location.z = dormer.z
        dress(obj, windows_mesh(dormer) if not dormer.problem else MeshData(), texture_size)


def sync_vents(storey, level: float, roofs: Roofs, hide: bool, texture_size: float) -> None:
    for obj in objects_of(storey, "VENT"):
        point = place_of(obj)[0]
        found = roofs.at(point)
        obj.hide_viewport = hide
        obj[PROBLEM_KEY] = "" if found else "There is no roof here"
        if not found:
            dress(obj, MeshData(), texture_size)
            continue
        z, normal = found
        flat = math.hypot(normal.x, normal.y)
        put(obj, point, turn_to((-normal.x / flat, -normal.y / flat)) if flat > 1e-3 else 0.0)
        obj.location.z = z - level
        dress(obj, vent_mesh(read(obj), flat / normal.z), texture_size)
