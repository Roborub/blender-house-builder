"""Keeps a drawn building's Blender objects in step with its floor plan.

The plan is an object made of points and edges, so it can also be edited in Blender's
own Edit Mode. The other objects are generated from it and follow it around.
"""

from __future__ import annotations

import math
from dataclasses import fields, replace

import bmesh
import bpy

from . import opening_objects as openings
from . import room_records
from .building import PARTS, build_collision, build_parts
from .building_params import BuildingParams, WallSettings
from .meshes import SMOOTH_ANGLE, ROLE_KEY, add_surface, new_mesh, remove, smooth, swap_mesh, with_role
from .openings import place
from .plan import Layout, Plan, Wall
from .state import paused

PART_KEY = "house_builder_part"
HEIGHT, THICKNESS = "wall_height", "wall_thickness"
CURVE = "curve_radius"  # Stored on the plan's points. 0 is a sharp corner.
COVERS = ("Ceiling", "Roof")  # What hides the rooms from above.

_open: set[str] = set()  # Buildings without their top, while a tool is at work.


def keep_open(names) -> None:
    """Leave the roof and ceiling off only these buildings until the next call."""
    changed = _open.symmetric_difference(names)
    _open.clear()
    _open.update(names)
    for name in changed:
        collection = bpy.data.collections.get(name)
        if collection and plan_object(collection):
            show_covers(collection)


def show_covers(collection) -> None:
    """Show or hide the roof and ceiling, as the settings and tools want."""
    hide = collection.name in _open or not plan_object(collection).house_builder.show_roof
    for obj in with_role(collection, "PART"):
        if obj[PART_KEY] in COVERS:
            obj.hide_viewport = hide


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
        remove(obj)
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
        radius = bm.verts.layers.float.get(CURVE)
        radii = [v[radius] for v in bm.verts] if radius else []
        height = bm.edges.layers.float.get(HEIGHT)
        thickness = bm.edges.layers.float.get(THICKNESS)
        walls = [
            wall(e.verts[0].index, e.verts[1].index, e[height] if height else 0,
                 e[thickness] if thickness else 0)
            for e in bm.edges
        ]
    else:
        points = [v.co.xy[:] for v in mesh.vertices]
        radius = mesh.attributes.get(CURVE)
        radii = [d.value for d in radius.data] if radius else []
        sizes = []
        for key in (HEIGHT, THICKNESS):
            attribute = mesh.attributes.get(key)
            values = [0.0] * len(mesh.edges)
            if attribute:
                attribute.data.foreach_get("value", values)
            sizes.append([round(v, 5) for v in values])  # Undo single precision.
        walls = [wall(*e.vertices, h, t) for e, h, t in zip(mesh.edges, *sizes)]
    plan = Plan.from_walls(points, walls, {i: round(r, 5) for i, r in enumerate(radii) if r > 0})
    plan.curve_steps = obj.house_builder.curve_steps
    return plan


def write_plan(obj, plan: Plan) -> None:
    mesh = obj.data
    mesh.clear_geometry()
    mesh.from_pydata([(*p, 0.0) for p in plan.points], [(w.a, w.b) for w in plan.walls], [])
    for key, values in ((HEIGHT, [w.height for w in plan.walls]),
                        (THICKNESS, [w.thickness for w in plan.walls])):
        attribute = mesh.attributes.get(key) or mesh.attributes.new(key, "FLOAT", "EDGE")
        attribute.data.foreach_set("value", values)
    radius = mesh.attributes.get(CURVE) or mesh.attributes.new(CURVE, "FLOAT", "POINT")
    radius.data.foreach_set("value", [plan.curves.get(i, 0.0) for i in range(len(plan.points))])
    openings.number_walls(mesh)
    mesh.update()


def rebuild(collection, plan: Plan | None = None, draft: bool = False) -> None:
    """Regenerate every part. Changes nothing if the plan can't be built.

    Without ``plan`` the walls come from the plan object, and doors and windows follow
    any walls that were moved there. A ``draft`` is for previews. It leaves the roof, the
    ceiling and the collision as they are, and leaves out UVs.
    """
    source = plan_object(collection)
    settings = source.house_builder
    follow = plan is None
    if plan is None:
        plan = read_plan(source, bpy.context.scene.house_builder_wall.read())
    params = settings.read()
    plan.curve_steps = params.curve_steps
    layout = Layout(plan)
    objects = openings.objects_of(collection)
    items = [openings.read(o) for o in objects]
    if follow:
        items = openings.follow_walls(source, objects, items)
    placed = place(layout, items)
    cuts = [p for p in placed if p]
    matches = room_records.match(settings, layout)
    styles = room_records.styles(settings, matches, params)
    if draft:
        styles = [replace(s, roof="NONE", ceiling=False) for s in styles]
    parts = build_parts(layout, params, cuts, styles)
    if source.mode != "EDIT":
        write_plan(source, plan)

    old = {o[PART_KEY]: o for o in with_role(collection, "PART")}
    for name in PARTS:
        obj = old.pop(name, None)
        if draft and name in COVERS:
            continue
        if name not in parts:
            if obj:
                remove(obj)
            continue
        mesh = new_mesh(f"{collection.name}_{name}", parts[name])
        add_surface(mesh, parts[name], params.texture_size, uvs=not draft)
        if name == "Trim":
            smooth(mesh)
        elif layout.curves and name in {"Walls", "Roof"}:
            pieces = params.curve_steps if name == "Walls" else max(2, params.curve_steps // 2)
            smooth(mesh, min(SMOOTH_ANGLE, 1.3 * math.pi / 2 / pieces))
        obj = _place(collection, source, obj, mesh, f"PART_{PARTS.index(name)}", name)
        if name in COVERS:
            obj.hide_viewport = collection.name in _open or not settings.show_roof
    openings.sync(collection, source, layout, objects, placed, params.texture_size, draft)
    if draft:
        return
    room_records.write(settings, layout, matches)
    for obj in with_role(collection, "COLLISION"):
        remove(obj)
    hulls = build_collision(layout, params, cuts, styles)
    pieces = [(name, piece) for name, group in hulls.items() for piece in group]
    for i, (name, piece) in enumerate(pieces):
        mesh = new_mesh(f"{collection.name}_Collision_{i:02d}", piece)
        obj = _place(collection, source, None, mesh, f"COLLISION_{i:03d}", name)
        obj.display_type = "WIRE"
        obj.hide_viewport = obj.hide_render = True


def _place(collection, source, obj, mesh, role, part):
    """Give a part its new mesh, keeping the object if there already is one."""
    if obj is None:
        obj = bpy.data.objects.new(mesh.name, mesh)
        obj[ROLE_KEY], obj[PART_KEY] = role, part
        obj.parent = source
        collection.objects.link(obj)
        return obj
    swap_mesh(obj, mesh)
    return obj
