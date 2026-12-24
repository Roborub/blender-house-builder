"""The Blender objects of stairs.

Each staircase is an object on the plan of the storey where it starts, with settings of
its own. The rebuild opens the ceiling and the floor above it.
"""

from __future__ import annotations

import math

import bpy

from .materials import choices
from .meshes import ROLE_KEY, add_surface, new_mesh, remove, swap_mesh, with_role
from .plan import Plan, Point, segment_position
from .properties import write_params
from .stair_params import StairParams
from .stairs import layout, opening, stair_collision, stair_mesh
from .state import paused

HULL_ROLE = "COLLISION_STAIRS"
PART_KEY = "house_builder_part"
LOOK_KEY = "house_builder_look"
COUNT_KEY = "house_builder_stairs"
NEAR_WALL = 0.15  # Railings closer than this to a wall are left out.


def find_stairs(obj) -> bpy.types.Object | None:
    return obj if obj and obj.get(ROLE_KEY) == "STAIRS" else None


def objects_of(storey) -> list[bpy.types.Object]:
    return with_role(storey, "STAIRS")


def write_settings(group, params: StairParams) -> None:
    with paused():
        write_params(group, params)


def create(storey, source, params: StairParams, point: Point, angle: float) -> bpy.types.Object:
    """Add stairs. The next rebuild gives them a mesh and opens the floor above."""
    label = f"{storey.name}_Stairs"
    obj = bpy.data.objects.new(label, bpy.data.meshes.new(label))
    obj[ROLE_KEY] = "STAIRS"
    obj.parent = source
    obj.lock_location = obj.lock_rotation = obj.lock_scale = (True, True, True)
    storey.objects.link(obj)
    write_settings(obj.house_builder_stairs, params)
    put(obj, point, angle)
    return obj


def put(obj, point: Point, angle: float) -> None:
    obj.location = (*point, 0.0)
    obj.rotation_euler = (0.0, 0.0, angle)


def place_of(obj) -> tuple[Point, float]:
    return tuple(round(c, 5) for c in obj.location.xy), round(obj.rotation_euler.z, 6)


def turned(points, point: Point, angle: float) -> list[Point]:
    """From the stairs' own space to the plan."""
    s, c = math.sin(angle), math.cos(angle)
    if abs(s) < 1e-6 or abs(c) < 1e-6:  # Straight stays exactly straight.
        s, c = round(s), round(c)
    return [(point[0] + x * c - y * s, point[1] + x * s + y * c) for x, y in points]


def snapshot(storey) -> list:
    return [(o.house_builder_stairs.read(), *place_of(o)) for o in objects_of(storey)]


def restore(storey, source, saved) -> None:
    for obj in objects_of(storey):
        remove(obj)
    for params, point, angle in saved:
        create(storey, source, params, point, angle)


def holes(storey, rise: float, slab: float) -> list[list[Point]]:
    """What the stairs of a storey cut from its ceiling and the floor above."""
    result = []
    for obj in objects_of(storey):
        params = obj.house_builder_stairs.read()
        result += [turned(hole, *place_of(obj))
                   for hole in opening(layout(params, rise), params, slab)]
    return result


def lost_some(storey, source) -> bool:
    """Whether stairs were deleted by hand since the last rebuild."""
    return len(objects_of(storey)) < source.get(COUNT_KEY, 0)


def drop_broken(storey) -> None:
    """Take away the collision of stairs that are gone."""
    names = {o.name for o in objects_of(storey)}
    for hull in with_role(storey, HULL_ROLE):
        if hull[PART_KEY] not in names:
            remove(hull)


def sync(storey, source, rise, slab, plans: list[Plan | None], texture_size) -> None:
    """Give stairs that changed a new mesh and collision."""
    drop_broken(storey)
    found = objects_of(storey)
    source[COUNT_KEY] = len(found)
    for obj in found:
        params = obj.house_builder_stairs.read()
        place = place_of(obj)
        look = repr((params, place, rise, slab, plans, texture_size, obj.name, "solid railings"))
        if obj.get(LOOK_KEY) == look:
            continue
        beside = [_beside(plan, place) if plan else None for plan in plans]
        data = stair_mesh(params, rise, slab, *beside)
        data.paint(choices(params))
        mesh = new_mesh(obj.name, data)
        add_surface(mesh, data, texture_size)
        swap_mesh(obj, mesh)
        for hull in with_role(storey, HULL_ROLE):
            if hull[PART_KEY] == obj.name:
                remove(hull)
        for i, piece in enumerate(stair_collision(params, rise, slab, *beside)):
            mesh = new_mesh(f"{storey.name}_Collision_{obj.name[len(storey.name) + 1:]}_{i:02d}", piece)
            hull = bpy.data.objects.new(mesh.name, mesh)
            hull[ROLE_KEY], hull[PART_KEY] = HULL_ROLE, obj.name
            hull.parent = source
            put(hull, *place)
            hull.display_type = "WIRE"
            hull.hide_viewport = hull.hide_render = True
            storey.objects.link(hull)
        obj[LOOK_KEY] = look


def _beside(plan: Plan, place):
    walls = [(*plan.ends(w), w.thickness / 2) for w in plan.walls]

    def beside(p):
        p = turned([p], *place)[0]
        for a, b, half in walls:
            along, away = segment_position(p, a, b)
            if away < half + NEAR_WALL and -0.1 < along < math.dist(a, b) + 0.1:
                return True
        return False

    return beside
