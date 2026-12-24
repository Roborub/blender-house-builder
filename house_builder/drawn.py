"""Keeps a drawn building's Blender objects in step with its floor plan.

The plan is an object made of points and edges, so it can also be edited in Blender's
own Edit Mode. The other objects are generated from it and follow it around.
"""

from __future__ import annotations

import json
import math
from array import array
from collections import Counter
from dataclasses import asdict, dataclass, field
from hashlib import blake2b

import bmesh
import bpy

from . import exterior_objects as fixtures
from . import opening_objects as openings
from . import room_records, section_records, section_shape, stair_objects
from .attic import spaces
from .building import (
    Around, base_level, build_collision, building_heights, build_parts, find_gables, footprint,
    ground_level, outlines,
    roof_edges, vaulted_rooms, with_shape,
)
from .building_params import WallSettings
from .covers import cover_collision
from .exterior_params import ExteriorParams
from .looks import add_prefixes
from .materials import WALL, choice
from .meshes import (
    MADE_KEY, ROLE_KEY, SMOOTH_ANGLE, add_surface, fingerprint, is_current, new_mesh, remember,
    remove, smooth, swap_mesh, with_role,
)
from .meshdata import MeshData
from .openings import place
from .parts import OBJECTS, ON_ROOF, divide, hull_object, merge
from .plan import Apart, Fold, Front, Layout, Plan, Wall, contains
from .lids import lowered
from .porch import Site, is_under_section, porch_collision, porch_parts
from .properties import write_params
from .section_shape import frames
from .sections import level_of
from .shape import all_sheets, has_shape, inner_point, sheets_of, with_own_roof, without_shape
from .state import paused
from .storeys import (  # noqa: F401
    STOREY_KEY, find_storey as find_building, ground, is_cut_open, neighbours, plan_object, storeys,
)

PART_KEY = "house_builder_part"
HEIGHT, THICKNESS, SLOPE = "wall_height", "wall_thickness", "wall_slope"
CURVE = "curve_radius"  # Stored on the plan's points. 0 is a sharp corner.
TOP = "wall_top"  # The same, for corners that went up or down. 0 is as high as the walls.
FRONTS = "house_builder_fronts"  # The gables in front of the roof.
APART = "house_builder_apart"  # The rooms with a roof of their own, in the same way.
SHAPED = "house_builder_shaped"  # Whether the roof was shaped by hand.
FOLDS = "house_builder_folds"  # The cuts in the roof, as JSON on the plan object.
UPPER_FLOOR = 0.3  # Thickness of the floor between two storeys, to start with.
CHIMNEY = "Chimney"  # Made after all storeys, because it goes up through their roofs.
COVERS = (*ON_ROOF, CHIMNEY)  # What hides the rooms from above.
ROOF_FAILED = "house_builder_roof_failed"  # Whether slopes don't meet, so it is flat.
BUILT = "house_builder_built"  # What a storey was built from, see _all_of.
HULLS_KEY, HULLS = "house_builder_hulls", 3  # Goes up when more gets collision.
ROOM = "room"  # Stored on the faces of parts: the room's place in the list, from 1.

_plans: dict[str, tuple] = {}  # What read_plan found last for each plan object.
_known: dict[str, "Known"] = {}  # What known found last for each storey.
_shaped: dict[str, tuple] = {}  # What shaped_plan found last for each storey.
_gables: dict[str, tuple] = {}  # What add_gables found last for each storey.
_open: set[str] = set()  # Buildings without their top, while a tool is at work.
_roofed: set[str] = set()  # Those with their roof, even if the storeys above are hidden.


def keep_open(names, roofed=()) -> None:
    """Leave the roof and ceiling off only these buildings until the next call.

    Those in ``roofed`` show them, also where the storeys above are hidden.
    """
    changed = _open.symmetric_difference(names) | _roofed.symmetric_difference(roofed)
    _open.clear()
    _open.update(names)
    _roofed.clear()
    _roofed.update(roofed)
    for name in changed:
        collection = bpy.data.collections.get(name)
        if collection and plan_object(collection):
            show_covers(collection)


def _covers_hidden(collection) -> bool:
    shown = plan_object(ground(collection)).house_builder.show_roof
    cut = is_cut_open(collection) and collection.name not in _roofed
    return collection.name in _open or not shown or cut


def show_covers(collection) -> None:
    """Show or hide the roof and ceiling, as the settings and tools want."""
    hide = _covers_hidden(collection)
    shown = plan_object(ground(collection)).house_builder.show_roof
    for obj in with_role(collection, "PART"):
        if obj[PART_KEY] == "Gables":  # Those are walls too, so tools leave them.
            obj.hide_viewport = not shown or is_cut_open(collection)
        elif obj[PART_KEY] in COVERS:
            obj.hide_viewport = hide
    for kind in fixtures.ON_ROOF:
        for obj in fixtures.objects_of(collection, kind):
            obj.hide_viewport = hide


def all_plans() -> list[bpy.types.Object]:
    return [o for o in bpy.context.scene.objects if o.get(ROLE_KEY) == "PLAN"]


def new_building(matrix, name="Building") -> bpy.types.Collection:
    """An empty building, with the settings that new buildings start with."""
    scene = bpy.context.scene
    collection = _new_storey(scene.collection, name, scene.house_builder_new)
    source = plan_object(collection)
    source.matrix_world = matrix
    with paused():
        write_params(source.house_builder_exterior, scene.house_builder_exterior.read())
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
        write_params(plan.house_builder, settings.read())
    return collection


def add_storey(building, plan: Plan | None = None) -> bpy.types.Collection:
    """Put a storey on top of a building. It starts with the outside walls of the one below."""
    first = ground(building)
    stack = storeys(first)
    top = stack[-1]
    below = plan_object(top)
    if plan is None:
        plan = without_shape(outside_walls(read_plan(below)))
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


def plan_key(obj, defaults: WallSettings = WallSettings()) -> tuple | None:
    """All that read_plan reads, as it is stored, to tell whether it changed. None in Edit Mode."""
    if obj.mode == "EDIT":
        return None
    mesh = obj.data
    points = array("f", bytes(12 * len(mesh.vertices)))
    mesh.vertices.foreach_get("co", points)
    ends = array("i", bytes(8 * len(mesh.edges)))
    mesh.edges.foreach_get("vertices", ends)
    stored = [points.tobytes(), ends.tobytes()]
    for name in (HEIGHT, THICKNESS, SLOPE, CURVE, TOP):
        attribute = mesh.attributes.get(name)
        values = array("f", bytes(4 * len(attribute.data) if attribute else 0))
        if attribute:
            attribute.data.foreach_get("value", values)
        stored.append(values.tobytes())
    stored += [obj.get(name, "[]") for name in (FOLDS, APART, FRONTS)]
    return (*stored, section_records.stored(obj.house_builder), obj.house_builder.curve_steps,
            defaults)


def read_plan(obj, defaults: WallSettings = WallSettings()) -> Plan:
    """The walls of a plan object, including unfinished edits in Edit Mode.

    Edges that were added by hand have no size yet and get the default one.
    """
    key = plan_key(obj, defaults)
    if key is None:
        return _read_plan(obj, defaults)
    if _plans.get(obj.name, ("",))[0] != key:
        _plans[obj.name] = key, _read_plan(obj, defaults)
    return _plans[obj.name][1].copy()


def _read_plan(obj, defaults: WallSettings) -> Plan:
    def wall(a, b, height, thickness, slope):
        return Wall(a, b, height if height > 0 else defaults.wall_height,
                    thickness if thickness > 0 else defaults.wall_thickness, slope)

    mesh = obj.data
    if obj.mode == "EDIT":
        bm = bmesh.from_edit_mesh(mesh)
        bm.verts.index_update()
        points = [v.co.xy[:] for v in bm.verts]
        radius = bm.verts.layers.float.get(CURVE)
        radii = [v[radius] for v in bm.verts] if radius else []
        top = bm.verts.layers.float.get(TOP)
        tops = [v[top] for v in bm.verts] if top else []
        height = bm.edges.layers.float.get(HEIGHT)
        thickness = bm.edges.layers.float.get(THICKNESS)
        slope = bm.edges.layers.float.get(SLOPE)
        walls = [
            wall(e.verts[0].index, e.verts[1].index, e[height] if height else 0,
                 e[thickness] if thickness else 0, e[slope] if slope else 0.0)
            for e in bm.edges
        ]
    else:
        points = [v.co.xy[:] for v in mesh.vertices]
        radius = mesh.attributes.get(CURVE)
        radii = [d.value for d in radius.data] if radius else []
        top = mesh.attributes.get(TOP)
        tops = [d.value for d in top.data] if top else []
        sizes = []
        for key in (HEIGHT, THICKNESS, SLOPE):
            attribute = mesh.attributes.get(key)
            values = [0.0] * len(mesh.edges)
            if attribute:
                attribute.data.foreach_get("value", values)
            sizes.append([round(v, 5) for v in values])  # Undo single precision.
        walls = [wall(*e.vertices, *size) for e, *size in zip(mesh.edges, *sizes)]
    folds = [Fold(tuple(map(tuple, fold["points"])), tuple(fold["loose"]))
             if isinstance(fold, dict) else Fold(tuple(map(tuple, fold)))
             for fold in json.loads(obj.get(FOLDS, "[]"))]
    plan = Plan.from_walls(points, walls, {i: round(r, 5) for i, r in enumerate(radii) if r > 0},
                           {i: round(z, 5) for i, z in enumerate(tops) if z > 0}, folds)
    for room in json.loads(obj.get(APART, "[]")):
        plan.apart.append(Apart(tuple(room["spot"])))
        plan.top_at({(x, y): z for x, y, z in room["tops"]}, len(plan.apart))
    plan.fronts = [Front(tuple(f["spot"]), tuple(f["inward"]), f["width"], f["pitch"])
                   for f in json.loads(obj.get(FRONTS, "[]"))]
    plan.sections = section_records.read(obj.house_builder)
    plan.curve_steps = obj.house_builder.curve_steps
    return plan


def write_plan(obj, plan: Plan) -> None:
    mesh = obj.data
    mesh.clear_geometry()
    mesh.from_pydata([(*p, 0.0) for p in plan.points], [(w.a, w.b) for w in plan.walls], [])
    for key, values in ((HEIGHT, [w.height for w in plan.walls]),
                        (THICKNESS, [w.thickness for w in plan.walls]),
                        (SLOPE, [w.slope for w in plan.walls])):
        attribute = mesh.attributes.get(key) or mesh.attributes.new(key, "FLOAT", "EDGE")
        attribute.data.foreach_set("value", values)
    radius = mesh.attributes.get(CURVE) or mesh.attributes.new(CURVE, "FLOAT", "POINT")
    radius.data.foreach_set("value", [plan.curves.get(i, 0.0) for i in range(len(plan.points))])
    top = mesh.attributes.get(TOP) or mesh.attributes.new(TOP, "FLOAT", "POINT")
    top.data.foreach_set("value", [plan.tops.get(i, 0.0) for i in range(len(plan.points))])
    obj[FOLDS] = json.dumps([{"points": f.points, "loose": f.loose} for f in plan.folds])
    obj[APART] = json.dumps([
        {"spot": room.spot, "tops": [(*plan.points[i], z) for i, z in room.tops.items()]}
        for room in plan.apart])
    obj[FRONTS] = json.dumps([asdict(front) for front in plan.fronts])
    section_records.write(obj.house_builder, plan.sections)
    openings.number_walls(mesh)
    mesh.update()


@dataclass
class Known:
    """A storey as it is, for the tools to look at but not to change. ``found`` keeps what was
    worked out from it, with the outlines of the storey above that it was for."""

    key: tuple | None
    layout: Layout
    styles: list
    found: dict = field(default_factory=dict)

    def get(self, name: str, above, make):
        if self.found.get(name, (None,))[0] != above or name not in self.found:
            self.found[name] = above, make()
        return self.found[name][1]


def known(collection) -> Known:
    """The layout of a storey and the settings of its rooms. Kept until either changes, because
    the tools ask for it on every move of the mouse."""
    source = plan_object(collection)
    settings = source.house_builder
    stored = plan_key(source)
    params = settings.read()
    key = stored and (stored, params, room_records.stored(settings))
    last = _known.get(collection.name)
    if key is None or last is None or last.key != key:
        layout = Layout(read_plan(source))
        styles = room_records.styles(settings, room_records.match(settings, layout), params)
        last = _known[collection.name] = Known(key, layout, styles)
    return last


def layout_of(collection, plan: Plan | None = None) -> Layout:
    """The layout of a storey, with the gables that windows can go in."""
    if plan is None:
        here, above = known(collection), _above(collection)
        here.layout.gables, here.layout.lids = here.get(
            "gables", above, lambda: _gables_of(here.layout, here.styles, above))
        return here.layout
    settings = plan_object(collection).house_builder
    layout = Layout(plan)
    styles = room_records.styles(settings, room_records.match(settings, layout), settings.read())
    add_gables(collection, layout, styles)
    return layout


def slopes_above(collection) -> tuple:
    """The roofs of a storey and its rooms that follow them, for dormers."""
    here, above = known(collection), _above(collection)
    return here.get("slopes", above, lambda: (
        roof_edges(here.layout, here.styles, above), vaulted_rooms(here.layout, here.styles)))


def roofs_of(collection) -> list[tuple[Plan, list]]:
    """The plans of shapes_of for the storey as it is, each with its sheets. Only to look at."""
    here, above = known(collection), _above(collection)
    return here.get("roofs", above, lambda: [
        (made, all_sheets(made)) for made in shapes_of(collection, here.layout.source.copy())])


def roof_of_section(collection, plan: Plan, number: int) -> list:
    """The sheets of one roof section of a changed plan, to show while it is dragged."""
    layout = known(collection).layout
    level = level_of(plan.sections[number], layout, building_heights(layout))
    made = section_shape.frame(plan, number, layout, level, _above(collection))
    return sheets_of(made) or all_sheets(made)


def _gables_of(layout: Layout, styles, above) -> tuple:
    gables = find_gables(layout, styles, above)
    return gables, layout.lids


def add_gables(collection, layout: Layout, styles) -> None:
    above = _above(collection)
    key = repr((layout.source, styles, above))
    if _gables.get(collection.name, ("",))[0] != key:
        _gables[collection.name] = key, *_gables_of(layout, styles, above)
    _, layout.gables, layout.lids = _gables[collection.name]


def shaped_plan(collection, plan: Plan) -> Plan:
    """The plan with its roof as cuts and heights, to shape it by hand. Kept until it changes."""
    settings = plan_object(collection).house_builder
    layout = Layout(plan)
    styles = room_records.styles(settings, room_records.match(settings, layout), settings.read())
    above = _above(collection)
    key = repr((plan, styles, above))
    if _shaped.get(collection.name, ("",))[0] != key:
        _shaped[collection.name] = key, with_shape(plan, styles, above)
    return _shaped[collection.name][1].copy()


def shapes_of(collection, plan: Plan) -> list[Plan]:
    """The plans whose roofs can be shaped by hand: that of the storey, or with roof sections one
    for each of those and for the roofs beside them. Kept until something changes."""
    if not plan.sections:
        return [shaped_plan(collection, plan)]
    settings = plan_object(collection).house_builder
    layout = Layout(plan)
    styles = room_records.styles(settings, room_records.match(settings, layout), settings.read())
    above = _above(collection)
    key = repr((plan, styles, above))
    if _shaped.get(collection.name, ("",))[0] != key:
        _shaped[collection.name] = key, frames(plan, layout, styles, building_heights(layout), above)
    return [made.copy() for made in _shaped[collection.name][1]]


def with_section(collection, plan: Plan, made) -> Plan:
    """The plan with a new roof section. A roof that was shaped by hand stays, as sections too."""
    settings = plan_object(collection).house_builder
    layout = Layout(plan)
    styles = room_records.styles(settings, room_records.match(settings, layout), settings.read())
    return section_shape.with_section(plan, made, styles)


def own_roof(source, outline) -> bool:
    """Whether the room with this outline has a roof of its own."""
    return any(contains(outline, room["spot"]) for room in json.loads(source.get(APART, "[]")))


def set_own_roof(collection, outline, own: bool) -> None:
    """Give a room a roof of its own, or let it share the one of the rooms beside it.

    The roof keeps its shape, or starts as the one from the settings if it has none yet.
    """
    plan = read_plan(plan_object(collection))
    spot = inner_point(outline)
    shaped = any(has_shape(plan, sheet) for sheet in all_sheets(plan))
    plan = with_own_roof(plan, spot, own)
    rebuild(collection, plan if shaped or not own else shaped_plan(collection, plan))


def rebuild(collection, plan: Plan | None = None, draft: bool = False,
            roof: bool = False) -> None:
    """Regenerate a storey, and what it changes above and below. See _rebuild."""
    if not draft:
        add_prefixes()
    _rebuild(collection, plan, draft, roof)
    if draft:
        return
    if set_levels(collection):  # Stairs got longer or shorter, and so did their openings.
        _rebuild(collection)
    stack = storeys(collection)
    here = stack.index(collection)
    for other in stack[max(0, here - 1):]:  # Supports may stand on this storey from high up.
        if other != collection and plan_object(other).mode != "EDIT":
            try:
                if plan_object(other).get(BUILT) != _all_of(other):
                    _rebuild(other)
                else:
                    show_covers(other)
            except ValueError as error:  # Its own walls have a problem, which shows there.
                print(f"House Builder: {other.name}: {error}")
    for storey in stack:
        _sync_stairs(storey)
    _sync_on_roof(stack)


def update_hulls(stack) -> None:
    """Build the storeys again whose collision is from an older version of this add-on."""
    for storey in stack:
        if plan_object(storey).get(HULLS_KEY) != HULLS and plan_object(storey).mode != "EDIT":
            rebuild(storey)


def _all_of(collection) -> str:
    """All that the parts of a storey depend on, to tell whether it has to be built again."""
    source = plan_object(collection)
    here = known(collection)
    stored = (here.key, source.house_builder.read(), _around(collection), exterior_of(collection),
              _site_beside(collection), [openings.read(o) for o in openings.objects_of(collection)],
              fixtures.snapshot(collection), sorted((o.name, [m.name if m else "" for m in o.data.materials])
                     for o in collection.objects if o.type == "MESH"))
    return blake2b(repr(stored).encode(), digest_size=12).hexdigest()


def _sync_stairs(storey) -> None:
    above = neighbours(storey)[1]
    plans = [_plan_of(s) if s else None for s in (storey, above)]
    rise, slab = climb(storey)
    texture_size = plan_object(storey).house_builder.texture_size
    stair_objects.sync(storey, plan_object(storey), rise, slab, plans, texture_size)


def _sync_on_roof(stack) -> None:
    """Bring vents, fireplaces and chimneys up to date. They depend on all the roofs."""
    if not any(fixtures.objects_of(s) for s in stack):
        for storey in stack:
            _place_part(storey, CHIMNEY, None)
        return
    levels = {s: plan_object(s).location.z if i else 0.0 for i, s in enumerate(stack)}
    roofs = fixtures.Roofs([
        (o.data, levels[s]) for s in stack for o in with_role(s, "PART")
        if o[PART_KEY] in {"Roof", "Gutters"}])
    for storey in stack:
        source = plan_object(storey)
        texture_size = source.house_builder.texture_size
        fixtures.sync_vents(storey, levels[storey], roofs, _covers_hidden(storey), texture_size)
        layout = layout_of(storey, _plan_of(storey))
        placed = place(layout, [openings.read(o) for o in openings.objects_of(storey)])
        around = _around(storey)
        ground = around.height_below if around.below is not None else (
            lambda p, z=_ground(storey, layout, around): z)
        chimneys, hulls = fixtures.sync_fireplaces(
            storey, layout, placed, _height(source), levels[storey], roofs, ground, texture_size)
        _place_part(storey, CHIMNEY, chimneys if chimneys.faces else None)
        _set_hulls(storey, source, hulls, fixtures.HULL_ROLE)


def _ground(storey, layout, around) -> float:
    settings = plan_object(storey).house_builder
    params = settings.read()
    styles = room_records.styles(settings, room_records.match(settings, layout), params)
    return ground_level(params, styles, exterior_of(storey))


def exterior_of(collection) -> ExteriorParams:
    """The outside is the same for all storeys. The ground floor has its settings."""
    return plan_object(ground(collection)).house_builder_exterior.read()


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
        around.above = _above(collection)
        around.ceiling_holes = stair_objects.holes(collection, *climb(collection))
    if below:
        around.floor_holes = stair_objects.holes(below, *climb(below))
        around.walls_below = read_plan(plan_object(below))
        _look_down(collection, around)
        around.below = _outlines(below, "ceiling")
    return around


def _above(collection) -> list:
    """The outlines of the rooms and balconies of the storey above."""
    above = neighbours(collection)[1]
    return _outlines(above) + fixtures.outlines(above) if above else []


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
    exterior = exterior_of(collection)
    around.ground = level - (
        exterior.foundation_height if exterior.foundation != "NONE"
        else base.floor_thickness if base.floor else 0.0)


def outlines_above(collection) -> list:
    """Where the storey above stands, which no roof covers."""
    above = neighbours(collection)[1]
    return _outlines(above) if above else []


def _outlines(collection, switch=None) -> list:
    try:
        here = known(collection)
    except ValueError:
        return []
    return list(here.get(f"outlines {switch}", None, lambda: outlines(
        here.layout, here.styles, switch)))


def _footprint(collection) -> list:
    try:
        here = known(collection)
    except ValueError:
        return []
    return list(here.get("footprint", None, lambda: footprint(here.layout)))


def _site(collection, layout, params, styles, around, exterior) -> Site:
    """What porches and steps of a storey stand next to."""
    below, above = neighbours(collection)
    base = base_level(params, styles, around, exterior)
    base = base if base < 0 else -0.15
    site = Site(
        house=footprint(layout), walls=[(*layout.plan.ends(w), w.thickness / 2)
                                        for w in layout.plan.walls],
        base=base, ledge=exterior.foundation_ledge if exterior.foundation == "SOLID" else 0.0,
        ceiling=max((w.height for w in (layout.source if layout.sheets else layout.plan).walls),
                    default=2.7),
        roof=Counter(styles or [params]).most_common(1)[0][0],
        outer=choice(WALL, params.outside_material), exterior=exterior)
    if layout.sheets or any(s.vaulted for s in styles):
        site.spaces = spaces(
            layout, styles, roof_edges(layout, styles, around.above, shaped=False))
    if plan_sections := layout.source.sections:
        heights = building_heights(layout)
        site.sections = [(list(s.points), level_of(s, layout, heights)) for s in plan_sections]
    if above:
        site.above = _footprint(above)
    if below:
        site.below, site.height_below = _footprint(below), around.height_below
    else:
        site.ground = min(base, ground_level(params, styles, exterior))
    return site


def site_of(collection) -> Site:
    """The same, for tools that show where something will go."""
    here, around, exterior = known(collection), _around(collection), exterior_of(collection)
    params = plan_object(collection).house_builder.read()
    return here.get("site", (params, around, exterior, _site_beside(collection)), lambda: _site(
        collection, here.layout, params, here.styles, around, exterior))


def _site_beside(collection) -> list:
    """What a site has of the storeys above and below."""
    return [_footprint(storey) if storey else None for storey in neighbours(collection)]


def _rebuild(collection, plan: Plan | None = None, draft: bool = False,
             roof: bool = False) -> None:
    """Regenerate every part. Changes nothing if the plan can't be built.

    Without ``plan`` the walls come from the plan object, and doors and windows follow
    any walls that were moved there. A ``draft`` is for previews. It leaves the roof, the
    ceiling and the collision as they are, and leaves out UVs. With ``roof`` it does the roof too.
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
    matches = room_records.match(settings, layout)
    styles = room_records.styles(settings, matches, params)
    add_gables(collection, layout, styles)
    placed = place(layout, items)
    cuts = [p for p in placed if p]
    around = _around(collection)
    exterior = exterior_of(collection)
    site = _site(collection, layout, params, styles, around, exterior)
    porches = [(o, fixtures.outline_of(o), fixtures.read(o))
               for o in fixtures.objects_of(collection, "PORCH")]
    fixtures.place_steps(collection, site)
    around.porches = [outline for _, outline, _ in porches]
    around.steps = [point for point, _ in site.steps]
    problems = []
    dormers = [] if draft and not roof else fixtures.dormers_of(collection)
    parts = build_parts(layout, params, cuts, styles, around, exterior, problems, dormers)
    source[ROOF_FAILED] = bool(problems)
    for obj, outline, chosen in porches:
        made = porch_parts(outline, chosen, site)
        obj[fixtures.COVERED_KEY] = is_under_section(outline, chosen, site)
        fixtures.dress(obj, made.pop("Deck"), params.texture_size)
        if layout.lids and obj[fixtures.COVERED_KEY]:
            made = {name: lowered(mesh, layout.lids) for name, mesh in made.items()}
        merge(parts, made)
    covers = cover_collision(parts, layout, cuts, dormers) if not draft else {}
    parts = divide(parts)
    if source.mode != "EDIT":
        if plan.apart and not draft:  # Walls may have moved closer to these places.
            for room in plan.apart:
                walls = next((r.centre for r in layout.rooms if contains(r.centre, room.spot)), None)
                room.spot = inner_point(walls) if walls else room.spot
        write_plan(source, plan)
    source[SHAPED] = bool(layout.sheets)
    if not draft:
        room_records.write(settings, layout, matches)
    numbers = [0 if i is None else i + 1 for i, _ in room_records.match(settings, layout)]

    old = {o[PART_KEY]: o for o in with_role(collection, "PART")}
    for name in OBJECTS:
        if draft and not roof and name in COVERS and name != "Gables":
            continue
        if name not in parts:
            if name in old:
                remove(old[name])
            continue
        data = parts[name]
        curves = params.curve_steps if layout.curves else 0
        key = fingerprint(data, params.texture_size, curves, numbers)
        if is_current(old.get(name), key, data, uvs=not draft):
            continue
        mesh = new_mesh(f"{collection.name}_{name}", data)
        add_surface(mesh, data, params.texture_size, uvs=not draft)
        if any(room >= 0 for room in data.rooms):
            mesh.attributes.new(ROOM, "INT", "FACE").data.foreach_set(
                "value", [numbers[room] if room >= 0 else 0 for room in data.rooms])
        if name in {"Trim", "Supports", "Gutters", "Railings", "Steps"}:
            smooth(mesh)
        elif layout.curves and name in _CURVED:
            pieces = params.curve_steps
            if name in {"Roof", "RoofTrim"}:
                pieces = max(2, pieces // 2)
            smooth(mesh, min(SMOOTH_ANGLE, 1.3 * math.pi / 2 / pieces))
        remember(_place(collection, source, old.get(name), mesh, name), key, uvs=not draft)
    show_covers(collection)
    openings.sync(collection, source, layout, objects, placed, params.texture_size, draft)
    if roof or not draft:
        hidden = _covers_hidden(collection)
        fixtures.sync_dormers(collection, dormers, hidden, params.texture_size)
    if draft:
        return
    hulls = [(hull_object(name, parts), piece)
             for name, group in {**build_collision(
                 layout, params, cuts, styles, around, exterior), **covers}.items()
             for piece in group]
    for obj, outline, chosen in porches:
        hulls += [(obj.name, piece) for piece in porch_collision(outline, chosen, site)]
    if around.below is None:
        hulls += fixtures.sync_steps(collection, -site.ground, params.texture_size)
    fixtures.note_count(collection, source)
    _set_hulls(collection, source, hulls, "COLLISION")
    source[BUILT], source[HULLS_KEY] = _all_of(collection), HULLS


_CURVED = {"Walls", "ExteriorWalls", "Roof", "RoofTrim", "Foundation", "Siding", "ExteriorTrim"}


def _set_hulls(collection, source, hulls, role: str) -> None:
    """Replace collision: pairs of the part or object that it belongs to, and a convex mesh."""
    if role == "COLLISION":
        others = {stair_objects.HULL_ROLE, fixtures.HULL_ROLE}
        old = [o for o in with_role(collection, role) if o[ROLE_KEY] not in others]
    else:
        old = with_role(collection, role)
    key = fingerprint(MeshData(), [(name, fingerprint(piece)) for name, piece in hulls])
    if len(old) == len(hulls) and all(o.get(MADE_KEY) == key for o in old):
        return
    for obj in old:
        remove(obj)
    word = role.title().replace("_", "")
    for i, (name, piece) in enumerate(hulls):
        mesh = new_mesh(f"{collection.name}_{word}_{i:02d}", piece)
        obj = bpy.data.objects.new(mesh.name, mesh)
        obj[ROLE_KEY] = role if role != "COLLISION" else f"{role}_{i:03d}"
        obj[PART_KEY] = name
        obj[MADE_KEY] = key
        obj.parent = source
        collection.objects.link(obj)
        obj.display_type = "WIRE"
        obj.hide_viewport = obj.hide_render = True


def _place_part(collection, name: str, data) -> None:
    """Give a storey a part that _rebuild leaves alone, or take it away."""
    source = plan_object(collection)
    old = next((o for o in with_role(collection, "PART") if o[PART_KEY] == name), None)
    if data is None:
        if old:
            remove(old)
        return
    texture_size = source.house_builder.texture_size
    key = fingerprint(data, texture_size)
    if not is_current(old, key, data):
        mesh = new_mesh(f"{collection.name}_{name}", data)
        add_surface(mesh, data, texture_size)
        smooth(mesh)
        old = _place(collection, source, old, mesh, name)
        remember(old, key)
    old.hide_viewport = _covers_hidden(collection)


def _place(collection, source, obj, mesh, part):
    """Give a part its new mesh, keeping the object if there already is one."""
    if obj is None:
        obj = bpy.data.objects.new(mesh.name, mesh)
        order = [*OBJECTS, CHIMNEY].index(part)
        obj[ROLE_KEY], obj[PART_KEY] = f"PART_{order:02d}", part
        obj.parent = source
        collection.objects.link(obj)
        return obj
    swap_mesh(obj, mesh)
    return obj
