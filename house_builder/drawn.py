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
from . import room_records, stair_objects
from .building import (
    PARTS, Around, build_collision, build_parts, outlines,
)
from .building_params import BuildingParams, WallSettings
from .meshes import SMOOTH_ANGLE, ROLE_KEY, add_surface, new_mesh, remove, smooth, swap_mesh, with_role
from .openings import place
from .plan import Layout, Plan, Wall
from .state import paused
from .storeys import (  # noqa: F401
    STOREY_KEY, find_storey as find_building, ground, is_cut_open, neighbours, plan_object, storeys,
)

PART_KEY = "house_builder_part"
HEIGHT, THICKNESS = "wall_height", "wall_thickness"
CURVE = "curve_radius"  # Stored on the plan's points. 0 is a sharp corner.
UPPER_FLOOR = 0.3  # Thickness of the floor between two storeys, to start with.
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


def _covers_hidden(collection) -> bool:
    shown = plan_object(ground(collection)).house_builder.show_roof
    return collection.name in _open or not shown or is_cut_open(collection)


def show_covers(collection) -> None:
    """Show or hide the roof and ceiling, as the settings and tools want."""
    hide = _covers_hidden(collection)
    for obj in with_role(collection, "PART"):
        if obj[PART_KEY] in COVERS:
            obj.hide_viewport = hide


def all_plans() -> list[bpy.types.Object]:
    return [o for o in bpy.context.scene.objects if o.get(ROLE_KEY) == "PLAN"]


def new_building(matrix, name="Building") -> bpy.types.Collection:
    """An empty building, with the settings that new buildings start with."""
    scene = bpy.context.scene
    collection = _new_storey(scene.collection, name, scene.house_builder_new)
    plan_object(collection).matrix_world = matrix
    return collection


def _new_storey(parent, name, settings):
    collection = bpy.data.collections.new(name)
    parent.children.link(collection)
    plan = bpy.data.objects.new(f"{collection.name}_Plan", bpy.data.meshes.new("Plan"))
    plan.data.name = plan.name
    plan[ROLE_KEY] = "PLAN"
    plan.hide_render = True
    collection.objects.link(plan)
    with paused():
        for f in fields(BuildingParams):
            setattr(plan.house_builder, f.name, getattr(settings, f.name))
    return collection


def add_storey(building, plan: Plan | None = None) -> bpy.types.Collection:
    """Put a storey on top of a building. It starts with the outside walls of the one below."""
    first = ground(building)
    stack = storeys(first)
    top = stack[-1]
    below = plan_object(top)
    if plan is None:
        plan = outside_walls(read_plan(below))
    if not plan.walls:
        raise ValueError("Draw some walls on the floor below first")
    storey = _new_storey(first, f"{first.name}_Floor{len(stack) + 1}", below.house_builder)
    source = plan_object(storey)
    source[STOREY_KEY] = len(stack)
    source.parent = plan_object(first)
    source.lock_location = source.lock_rotation = source.lock_scale = (True, True, True)
    with paused():
        source.house_builder.floor_thickness = max(UPPER_FLOOR, below.house_builder.floor_thickness)
    rebuild(storey, plan)
    bpy.context.view_layer.update()
    return storey


def outside_walls(plan: Plan) -> Plan:
    """The walls around all rooms, without those between them."""
    layout = Layout(plan).without_loose_walls()
    keep = [layout.is_inside((i, 0)) != layout.is_inside((i, 1))
            for i in range(len(layout.plan.walls))]
    # Curves are made of short walls in the layout, so look their corners up in the plan.
    solid = {frozenset(layout.plan.ends(w)) for w, k in zip(layout.plan.walls, keep) if k}
    flat, _ = plan.flattened()
    result = plan.copy()
    result.remove_walls({
        i for i in range(len(plan.walls)) if frozenset(flat.ends(flat.walls[i])) not in solid})
    return result


def remove_storey(storey) -> None:
    """Take out a storey above the ground. The ones above it come down."""
    first = ground(storey)
    below = neighbours(storey)[0]
    if below is None:
        raise ValueError("The ground floor stays. Remove its walls instead")
    remove_building(storey)
    for i, other in enumerate(storeys(first)):
        if i:
            plan_object(other)[STOREY_KEY] = i
    rebuild(below)


def remove_building(collection) -> None:
    """Remove a storey, with everything above it if it's the ground floor."""
    if ground(collection) == collection:
        for storey in storeys(collection)[:0:-1]:
            remove_building(storey)
    for obj in list(collection.objects):
        remove(obj)
    bpy.data.collections.remove(collection)


def clear_away(collection) -> bool:
    """Remove a storey without walls, unless another one stands on it."""
    if neighbours(collection)[1]:
        rebuild(collection)
        return False
    below = neighbours(collection)[0]
    remove_building(collection)
    if below:
        rebuild(below)
    return True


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
    """Regenerate a storey, and what it changes above and below. See _rebuild."""
    _rebuild(collection, plan, draft)
    if draft:
        return
    if set_levels(collection):  # Stairs got longer or shorter, and so did their openings.
        _rebuild(collection)
    stack = storeys(collection)
    here = stack.index(collection)
    for other in stack[max(0, here - 1):]:  # Supports may stand on this storey from high up.
        if other != collection and plan_object(other).mode != "EDIT":
            try:
                _rebuild(other)
            except ValueError as error:  # Its own walls have a problem, which shows there.
                print(f"House Builder: {other.name}: {error}")
    for storey in stack:
        _sync_stairs(storey)


def _sync_stairs(storey) -> None:
    above = neighbours(storey)[1]
    plans = [_plan_of(s) if s else None for s in (storey, above)]
    rise, slab = climb(storey)
    texture_size = plan_object(storey).house_builder.texture_size
    stair_objects.sync(storey, plan_object(storey), rise, slab, plans, texture_size)


def _plan_of(storey) -> Plan:
    return read_plan(plan_object(storey)).flattened()[0]


def climb(storey) -> tuple[float, float]:
    """How high stairs go from a storey's floor, and how thick the floor above is."""
    source = plan_object(storey)
    above = neighbours(storey)[1]
    if above is None:
        return _height(source) + UPPER_FLOOR, UPPER_FLOOR
    slab = round(plan_object(above).house_builder.floor_thickness, 5)
    return _height(source) + slab, slab


def set_levels(building) -> bool:
    """Stack the storeys: each floor lies on the walls below it. Returns if any moved."""
    level = 0.0
    before = None
    moved = False
    for storey in storeys(building):
        source = plan_object(storey)
        if before is not None:
            level += _height(before) + source.house_builder.floor_thickness
            if abs(source.location.z - level) > 1e-5 or source.location.xy.length > 1e-5:
                source.location = (0.0, 0.0, level)
                moved = True
        before = source
    return moved


def _height(source) -> float:
    plan = read_plan(source)
    return max((w.height for w in plan.walls), default=WallSettings().wall_height)


def _around(collection) -> Around:
    """What the storeys above and below leave open or cover."""
    below, above = neighbours(collection)
    around = Around()
    if above:
        around.above = _outlines(above)
        around.ceiling_holes = stair_objects.holes(collection, *climb(collection))
    if below:
        around.floor_holes = stair_objects.holes(below, *climb(below))
        around.walls_below = read_plan(plan_object(below))
        _look_down(collection, around)
        around.below = _outlines(below, "ceiling")
    return around


def _look_down(collection, around: Around) -> None:
    """Find what supports stand on, as heights from this storey's floor."""
    stack = storeys(collection)
    stack = stack[:stack.index(collection)]
    level = -climb(stack[-1])[0]
    for i, storey in reversed(list(enumerate(stack))):
        if i < len(stack) - 1:  # The next one down never has a room below an overhang.
            level -= climb(storey)[0]
            top = level + _height(plan_object(storey))
            around.lower += [(outline, top) for outline in _outlines(storey)]
    base = plan_object(stack[0]).house_builder
    around.ground = level - (base.floor_thickness if base.floor else 0.0)


def _outlines(collection, switch=None) -> list:
    source = plan_object(collection)
    settings = source.house_builder
    try:
        layout = Layout(read_plan(source))
    except ValueError:
        return []
    styles = room_records.styles(settings, room_records.match(settings, layout), settings.read())
    return outlines(layout, styles, switch)


def _rebuild(collection, plan: Plan | None = None, draft: bool = False) -> None:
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
    around = _around(collection)
    parts = build_parts(layout, params, cuts, styles, around)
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
        elif name == "Supports":
            smooth(mesh)
        elif layout.curves and name in {"Walls", "Roof"}:
            pieces = params.curve_steps if name == "Walls" else max(2, params.curve_steps // 2)
            smooth(mesh, min(SMOOTH_ANGLE, 1.3 * math.pi / 2 / pieces))
        obj = _place(collection, source, obj, mesh, f"PART_{PARTS.index(name)}", name)
        if name in COVERS:
            obj.hide_viewport = _covers_hidden(collection)
    openings.sync(collection, source, layout, objects, placed, params.texture_size, draft)
    if draft:
        return
    room_records.write(settings, layout, matches)
    for obj in with_role(collection, "COLLISION"):
        if obj[ROLE_KEY] != stair_objects.HULL_ROLE:
            remove(obj)
    hulls = build_collision(layout, params, cuts, styles, around)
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
