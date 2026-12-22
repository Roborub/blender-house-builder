"""Keeps a drawn building's Blender objects in step with its floor plan.

The plan is an object made of points and edges, so it can also be edited in Blender's
own Edit Mode. The other objects are generated from it and follow it around.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import fields

import bmesh
import bpy

from .builder import ROLE_KEY, add_surface, house_objects, new_mesh
from .building import PARTS, build_collision, build_parts
from .building_params import BuildingParams, WallSettings
from .plan import Plan, Wall

PART_KEY = "house_builder_part"
HEIGHT, THICKNESS = "wall_height", "wall_thickness"
COVERS = ("Ceiling", "Roof")  # What hides the rooms from above.
SMOOTH_ANGLE = 0.6  # Radians. Keeps the curves of the trim round and its corners sharp.


_paused = False
_open: set[str] = set()  # Buildings without their top, while the wall tool is at work.


def keep_open(name: str | None) -> None:
    """Leave the roof and ceiling off this building until another call changes it."""
    _open.clear()
    if name:
        _open.add(name)


@contextmanager
def paused():
    """Stop changed settings from rebuilding their building."""
    global _paused
    before, _paused = _paused, True
    try:
        yield
    finally:
        _paused = before


def is_paused() -> bool:
    return _paused


def find_building(obj) -> bpy.types.Collection | None:
    """The drawn building that an object belongs to."""
    if obj is None:
        return None
    return next((c for c in obj.users_collection if plan_object(c)), None)


def plan_object(collection) -> bpy.types.Object | None:
    return next((o for o in collection.objects if o.get(ROLE_KEY) == "PLAN"), None)


def all_plans() -> list[bpy.types.Object]:
    return [o for o in bpy.context.scene.objects if o.get(ROLE_KEY) == "PLAN"]


def new_building(matrix, name="Building") -> bpy.types.Collection:
    """An empty building, with the settings that new buildings start with."""
    scene = bpy.context.scene
    collection = bpy.data.collections.new(name)
    scene.collection.children.link(collection)
    plan = bpy.data.objects.new(f"{collection.name}_Plan", bpy.data.meshes.new("Plan"))
    plan.data.name = plan.name
    plan[ROLE_KEY] = "PLAN"
    plan.matrix_world = matrix
    plan.hide_render = True
    collection.objects.link(plan)
    with paused():
        for f in fields(BuildingParams):
            setattr(plan.house_builder, f.name, getattr(scene.house_builder_new, f.name))
    return collection


def remove_building(collection) -> None:
    for obj in list(collection.objects):
        mesh = obj.data
        bpy.data.objects.remove(obj)
        if mesh and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    bpy.data.collections.remove(collection)


def read_plan(obj, defaults: WallSettings = WallSettings()) -> Plan:
    """The walls of a plan object, including unfinished edits in Edit Mode.

    Edges that were added by hand have no size yet and get the default one.
    """
    def wall(a, b, height, thickness):
        return Wall(a, b, height if height > 0 else defaults.wall_height,
                    thickness if thickness > 0 else defaults.wall_thickness)

    mesh = obj.data
    if obj.mode == "EDIT":
        bm = bmesh.from_edit_mesh(mesh)
        bm.verts.index_update()
        points = [v.co.xy[:] for v in bm.verts]
        height = bm.edges.layers.float.get(HEIGHT)
        thickness = bm.edges.layers.float.get(THICKNESS)
        walls = [
            wall(e.verts[0].index, e.verts[1].index, e[height] if height else 0,
                 e[thickness] if thickness else 0)
            for e in bm.edges
        ]
    else:
        points = [v.co.xy[:] for v in mesh.vertices]
        sizes = []
        for key in (HEIGHT, THICKNESS):
            attribute = mesh.attributes.get(key)
            values = [0.0] * len(mesh.edges)
            if attribute:
                attribute.data.foreach_get("value", values)
            sizes.append([round(v, 5) for v in values])  # Undo single precision.
        walls = [wall(*e.vertices, h, t) for e, h, t in zip(mesh.edges, *sizes)]
    return Plan.from_walls(points, walls)


def write_plan(obj, plan: Plan) -> None:
    mesh = obj.data
    mesh.clear_geometry()
    mesh.from_pydata([(*p, 0.0) for p in plan.points], [(w.a, w.b) for w in plan.walls], [])
    for key, values in ((HEIGHT, [w.height for w in plan.walls]),
                        (THICKNESS, [w.thickness for w in plan.walls])):
        attribute = mesh.attributes.get(key) or mesh.attributes.new(key, "FLOAT", "EDGE")
        attribute.data.foreach_set("value", values)
    mesh.update()


def rebuild(collection, plan: Plan | None = None) -> None:
    """Regenerate every part. Changes nothing if the plan can't be built."""
    source = plan_object(collection)
    settings = source.house_builder
    if plan is None:
        plan = read_plan(source, bpy.context.scene.house_builder_wall.read())
    params = settings.read()
    parts = build_parts(plan, params)
    hulls = build_collision(plan, params)
    if source.mode != "EDIT":
        write_plan(source, plan)

    old = {o[PART_KEY]: o for o in house_objects(collection, "PART")}
    for name in PARTS:
        obj = old.pop(name, None)
        if name not in parts:
            if obj:
                _remove(obj)
            continue
        mesh = new_mesh(f"{collection.name}_{name}", parts[name])
        add_surface(mesh, parts[name], params.texture_size)
        if name == "Trim":
            mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
            mesh.set_sharp_from_angle(angle=SMOOTH_ANGLE)
        obj = _place(collection, source, obj, mesh, f"PART_{PARTS.index(name)}", name)
        if name in COVERS:
            obj.hide_viewport = collection.name in _open or not settings.show_roof
    for obj in house_objects(collection, "COLLISION"):
        _remove(obj)
    pieces = [(name, piece) for name, group in hulls.items() for piece in group]
    for i, (name, piece) in enumerate(pieces):
        mesh = new_mesh(f"{collection.name}_Collision_{i:02d}", piece)
        obj = _place(collection, source, None, mesh, f"COLLISION_{i:03d}", name)
        obj.display_type = "WIRE"
        obj.hide_viewport = obj.hide_render = True


def _place(collection, source, obj, mesh, role, part):
    """Give a part its new mesh, keeping the object if there already is one."""
    name = mesh.name
    if obj is None:
        obj = bpy.data.objects.new(name, mesh)
        obj[ROLE_KEY], obj[PART_KEY] = role, part
        obj.parent = source
        collection.objects.link(obj)
        return obj
    old = obj.data
    obj.data = mesh
    if old.users == 0:
        wanted = old.name
        bpy.data.meshes.remove(old)
        mesh.name = wanted
    return obj


def _remove(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
