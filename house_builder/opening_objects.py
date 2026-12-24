"""The Blender objects of doors and windows.

Each one is an object on the plan with its own settings. Where it stands is where the
hole goes. Doors carry their leaves as child objects that turn on their hinges.
"""

from __future__ import annotations

import math

import bmesh
import bpy

from .materials import choices
from .meshes import ROLE_KEY, add_surface, new_mesh, remove, smooth, swap_mesh, with_role
from .opening_mesh import door_frame_mesh, door_leaves, shutter_mesh, window_mesh
from .opening_params import DESIGNS, DOOR, SIZES, OpeningParams, design, settings_of
from .openings import Opening
from .plan import lerp
from .properties import assign
from .state import paused

KIND_KEY = "house_builder_kind"
ORDER_KEY = "house_builder_order"
LOOK_KEY = "house_builder_look"  # What the current mesh was made from.
PROBLEM_KEY = "house_builder_problem"
COUNT_KEY = "house_builder_openings"
LEAVES_KEY = "house_builder_leaves"
# Where on which wall it was last, to follow walls that are moved by hand.
WALL_KEY, SHARE_KEY, FLIP_KEY = "house_builder_wall", "house_builder_share", "house_builder_flip"
WALL_NUMBER = "wall_number"


def find_opening(obj) -> bpy.types.Object | None:
    """The door or window that an object is, or is part of."""
    if obj and obj.get(ROLE_KEY) == "LEAF":
        obj = obj.parent
    return obj if obj and obj.get(ROLE_KEY) == "OPENING" else None


def objects_of(collection) -> list[bpy.types.Object]:
    """The doors and windows of a building, oldest first."""
    return sorted(with_role(collection, "OPENING"), key=lambda o: (o[ORDER_KEY], o.name))


def settings(obj):
    """The settings of a door or window object."""
    return obj.house_builder_door if obj[KIND_KEY] == DOOR else obj.house_builder_window


def write_settings(group, params: OpeningParams, name: str = "", skip=()) -> None:
    with paused():
        if name:
            group.design = name
        for f in settings_of(params.kind):
            if f.name not in skip:
                assign(group, f.name, getattr(params, f.name))


def apply_design(group, kind: str, placed: bool) -> None:
    """Set everything that the chosen design defines. In a wall, the hole stays the same."""
    kept = [f.name for f in settings_of(kind) if f.metadata["material"]]
    if placed:
        kept += [*SIZES, "hinge_right", "open_angle"]
    write_settings(group, design(kind, group.design), skip=kept)


def read(obj) -> Opening:
    angle = obj.rotation_euler.z
    return Opening(settings(obj).read(), tuple(obj.location.xy),
                   (math.sin(angle), -math.cos(angle)))


def create(collection, source, opening: Opening, name: str = "") -> bpy.types.Object:
    """Add a door or window. The next rebuild gives it a mesh and cuts its hole."""
    kind = opening.params.kind
    label = f"{collection.name}_{kind.title()}"
    obj = bpy.data.objects.new(label, bpy.data.meshes.new(label))
    obj[ROLE_KEY], obj[KIND_KEY] = "OPENING", kind
    obj[ORDER_KEY] = 0
    obj.parent = source
    obj.lock_location = obj.lock_rotation = obj.lock_scale = (True, True, True)
    collection.objects.link(obj)
    write_settings(settings(obj), opening.params, name or DESIGNS[kind][0][0])
    move(collection, obj, opening)
    return obj


def move(collection, obj, opening: Opening) -> None:
    """Put a door or window elsewhere. The next rebuild moves its hole."""
    relocate(obj, opening)
    come_last(collection, obj)


def relocate(obj, opening: Opening) -> None:
    """Move a door or window along with its wall."""
    _put(obj, opening)
    obj[WALL_KEY] = 0  # It no longer follows its old wall.


def come_last(collection, obj) -> None:
    """Where two overlap, the last one gets no hole. That should be the one being changed."""
    others = [o[ORDER_KEY] for o in objects_of(collection) if o != obj]
    obj[ORDER_KEY] = max(others, default=0) + 1


def _put(obj, opening: Opening) -> None:
    obj.location.xy = opening.point
    obj.rotation_euler = (0.0, 0.0, math.atan2(opening.front[0], -opening.front[1]))


def leaves_of(obj) -> list[bpy.types.Object]:
    return sorted((o for o in obj.children if o.get(ROLE_KEY) == "LEAF"), key=lambda o: o.name)


def lost_some(collection, source) -> bool:
    """Whether doors or windows were deleted by hand since the last rebuild."""
    left = objects_of(collection)
    return len(left) < source.get(COUNT_KEY, 0) or any(_lost_leaf(collection, o) for o in left)


def drop_broken(collection) -> None:
    """Deleting the slab of a door in the viewport means deleting the door."""
    for obj in objects_of(collection):
        if _lost_leaf(collection, obj):
            delete(obj)


def _lost_leaf(collection, obj) -> bool:
    return sum(o.name in collection.objects for o in leaves_of(obj)) < obj.get(LEAVES_KEY, 0)


def delete(obj) -> None:
    for leaf in leaves_of(obj):
        remove(leaf)
    remove(obj)


def snapshot(collection, skip=None) -> list[tuple[Opening, str]]:
    """All that is needed to bring the doors and windows back, except for ``skip``."""
    return [(read(o), settings(o).design) for o in objects_of(collection) if o != skip]


def restore(collection, source, saved) -> None:
    """Bring back the doors and windows of a snapshot."""
    if snapshot(collection) == saved:
        return
    for obj in objects_of(collection):
        delete(obj)
    for opening, name in saved:
        create(collection, source, opening, name)


def sync(collection, source, layout, objects, placed, texture_size, draft) -> None:
    """Match the objects to where their openings ended up."""
    for leaf in with_role(collection, "LEAF"):
        if find_opening(leaf) is None:
            remove(leaf)  # Its door was deleted.
    count = 0
    for obj, spot in zip(objects, placed):
        if spot is None and source.mode != "EDIT":
            delete(obj)
            continue
        count += 1
        if spot is None:  # The edit may still be undone.
            obj[PROBLEM_KEY] = "Its wall is gone"
            continue
        wall = layout.plan.walls[spot.wall]
        straight = spot.wall < layout.straight
        along = layout.along_source(spot.wall, spot.centre) if straight else 0.0
        _put(obj, Opening(spot.params, spot.point(layout.plan), spot.front(layout)))
        obj.location.z = spot.z0
        obj[PROBLEM_KEY] = spot.problem
        if source.mode != "EDIT":
            obj[WALL_KEY] = spot.wall + 1 if straight else 0
            if straight:
                obj[SHARE_KEY] = along / layout.source.length(layout.source.walls[spot.wall])
            obj[FLIP_KEY] = spot.front_side
        with paused():
            settings(obj).position = along
        behind = is_behind(layout, spot)
        look = repr((spot.params, wall.thickness, texture_size, draft, behind))
        if obj.get(LOOK_KEY) != look:
            _dress(collection, obj, spot.params, wall.thickness, texture_size, not draft, behind)
            obj[LOOK_KEY] = look
    source[COUNT_KEY] = count


def is_behind(layout, placed) -> bool:
    """Whether the weather is at the back. Shutters go there, whichever way the window was put."""
    return (layout.is_inside((placed.wall, placed.front_side))
            and not layout.is_inside((placed.wall, 1 - placed.front_side)))


def preview_lines(params: OpeningParams, thickness: float, behind: bool) -> list:
    """The edges of a door or window as pairs of points, to show it before it is there."""
    meshes = [((0.0, 0.0), 0.0, _frame(params, thickness, behind))]
    if params.kind == DOOR:
        meshes += [((leaf.hinge, 0.0), leaf.turn, leaf.mesh)
                   for leaf in door_leaves(params, thickness)]
    lines = []
    for (x, y), turn, data in meshes:
        s, c = math.sin(turn), math.cos(turn)
        spots = [(x + p[0] * c - p[1] * s, y + p[0] * s + p[1] * c, p[2]) for p in data.vertices]
        edges = {frozenset(pair) for face in data.faces for pair in zip(face, face[1:] + face[:1])}
        lines += [spots[i] for edge in edges for i in edge]
    return lines


def _frame(params, thickness, behind):
    """All of a door or window that doesn't move."""
    data = (door_frame_mesh if params.kind == DOOR else window_mesh)(params, thickness)
    if params.shutters != "NONE":
        shutters = shutter_mesh(params, thickness, behind)
        data.take(shutters, [True] * len(shutters.faces))
    return data


def _dress(collection, obj, params, thickness, texture_size, uvs, behind=False) -> None:
    data = _frame(params, thickness, behind)
    swap_mesh(obj, _mesh(obj.name, data, params, texture_size, uvs))
    leaves = door_leaves(params, thickness) if params.kind == DOOR else []
    obj[LEAVES_KEY] = len(leaves)
    old = leaves_of(obj)
    for extra in old[len(leaves):]:
        remove(extra)
    for i, leaf in enumerate(leaves):
        mesh = _mesh(f"{obj.name}_Leaf{i + 1}", leaf.mesh, params, texture_size, uvs)
        if i < len(old):
            child = old[i]
            swap_mesh(child, mesh)
        else:
            child = bpy.data.objects.new(mesh.name, mesh)
            child[ROLE_KEY] = "LEAF"
            child.parent = obj
            collection.objects.link(child)
        child.location = (leaf.hinge, 0.0, 0.0)
        child.rotation_euler = (0.0, 0.0, leaf.turn)


def _mesh(name, data, params, texture_size, uvs):
    data.paint(choices(params))
    mesh = new_mesh(name, data)
    add_surface(mesh, data, texture_size, uvs)
    smooth(mesh)
    return mesh


def number_walls(mesh) -> None:
    """Number the plan's edges, so that walls are still known after they are moved."""
    attribute = mesh.attributes.get(WALL_NUMBER) or mesh.attributes.new(WALL_NUMBER, "INT", "EDGE")
    attribute.data.foreach_set("value", range(1, len(mesh.edges) + 1))


def follow_walls(source, objects, items: list[Opening]) -> list[Opening]:
    """Move openings along with walls that changed since the last rebuild."""
    ends: dict[int, list] = {}
    if source.mode == "EDIT":
        bm = bmesh.from_edit_mesh(source.data)
        layer = bm.edges.layers.int.get(WALL_NUMBER)
        for edge in bm.edges if layer else ():
            ends.setdefault(edge[layer], []).append([v.co.xy[:] for v in edge.verts])
    elif attribute := source.data.attributes.get(WALL_NUMBER):
        for edge, number in zip(source.data.edges, attribute.data):
            points = [source.data.vertices[v].co.xy[:] for v in edge.vertices]
            ends.setdefault(number.value, []).append(points)

    result = []
    for obj, item in zip(objects, items):
        walls = ends.get(obj.get(WALL_KEY, 0), [])
        if len(walls) == 1 and math.dist(*walls[0]) > 1e-4:  # A split wall didn't move.
            a, b = walls[0]
            length = math.dist(a, b)
            side = -1 if obj[FLIP_KEY] else 1
            front = (-(b[1] - a[1]) / length * side, (b[0] - a[0]) / length * side)
            item = Opening(item.params, lerp(a, b, obj[SHARE_KEY]), front)
        elif obj.get(WALL_KEY, 0) and not walls:
            item = Opening(item.params, (1e9, 1e9), item.front)  # Its wall is gone.
        result.append(item)
    return result
