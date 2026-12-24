"""Exports a building for a game engine."""

from __future__ import annotations

import shutil
from contextlib import contextmanager
from pathlib import Path

import bpy

from . import exterior_objects
from .drawn import PART_KEY, plan_object, update_hulls
from .meshes import remove, with_role
from .room_split import ROOM_KEY, split_rooms
from .storeys import ground, storeys

ENGINES = (
    ("UNITY", "Unity", "One FBX with one collision mesh"),
    ("UNREAL", "Unreal", "One FBX with UCX_ collision"),
    ("GLTF", "glTF", "One GLB, for Godot and others"),
)


IMPORTER = Path(__file__).parent / "unity" / "HouseBuilderImporter.cs"


def save_unity_importer(directory) -> Path:
    """Put the script that sets up houses in Unity into an Editor folder in ``directory``."""
    target = Path(directory) / "Editor"
    target.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(IMPORTER, target / IMPORTER.name))


def export_building(collection, directory, engine: str = "UNITY",
                    separate_rooms: bool = False) -> Path:
    """Write a building to one file in ``directory``, and return the file.

    With ``separate_rooms`` the inside of every room has objects of its own.
    """
    if engine not in {e[0] for e in ENGINES}:
        raise ValueError(f"Unknown engine: {engine}")
    collection = ground(collection)
    stack = storeys(collection)
    update_hulls(stack)

    def every(role):
        return [o for storey in stack for o in with_role(storey, role)]

    parts, hulls = every("PART"), every("COLLISION")
    if not parts:
        raise ValueError(f"{collection.name} has no walls to export")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    suffix = "glb" if engine == "GLTF" else "fbx"
    path = directory / f"{bpy.path.clean_name(collection.name)}.{suffix}"
    leaves = every("LEAF")
    dormers = [o for s in stack for o in exterior_objects.objects_of(s, "DORMER")
               if o.data.polygons]
    others = [o for role in ("STAIRS", "OPENING", "EXTERIOR") for o in every(role)
              if o.data.polygons]  # A vent without a roof has none.
    source = plan_object(collection)
    with _all_shown(stack), split_rooms(stack, parts if separate_rooms else []) as split:
        shown = [o for part in parts for o in split.get(part, [part])]
        names = {}
        if engine == "UNREAL":
            # Unreal matches collision to a mesh by the name after UCX_.
            by_part = {(p.parent, p[PART_KEY]): split.get(p, [p])[0].name for p in parts}
            by_part.update({(o.parent, o.name): o.name for o in others})
            for i, hull in enumerate(hulls):
                if (hull.parent, hull[PART_KEY]) in by_part:
                    names[hull] = f"UCX_{by_part[hull.parent, hull[PART_KEY]]}_{i:02d}"
        objects = [*shown, *others, *leaves]
        if engine != "UNITY":
            with _ready_to_export([*objects, *hulls], source, names, {}):
                _write(path, engine)
            return path
        with _unity_groups(stack, split, every("OPENING") + dormers, leaves, hulls) as (groups, extra):
            with _ready_to_export([*objects, *extra], source, names, groups):
                _write(path, engine)
    return path


@contextmanager
def _unity_groups(stack, split, frames, leaves, hulls):
    """Empties that keep the hierarchy tidy, and the collision as a single mesh.

    Yields the group of each object that is in one, and the new objects. Blender bakes the axes
    for Unity wrongly where a parent has a parent itself, so groups have none, and door leaves
    stand next to their frames. They still turn on their hinges.
    """
    home = stack[0]
    plan = plan_object(home)
    groups, extra = {}, []

    def new(name, data=None):
        obj = bpy.data.objects.new(name, data)
        home.objects.link(obj)
        extra.append(obj)
        return obj

    try:
        if hulls:
            name = f"{home.name}_Collision"
            new(name, _joined(name, plan, hulls)).parent = plan
        if frames:
            group = new(f"{home.name}_DoorsAndWindows")
            groups.update({o: group for o in [*frames, *leaves]})
        for storey in stack:
            rooms = plan_object(storey).house_builder.rooms
            for number, room in enumerate(rooms, 1):
                pieces = [o for made in split.values() for o in made
                          if o.name in storey.objects and o.get(ROOM_KEY) == number]
                if pieces:
                    group = new(f"{storey.name}_{room.name}")
                    groups.update({o: group for o in pieces})
        yield groups, extra
    finally:
        for obj in extra:
            if obj.data:
                remove(obj)
            else:
                bpy.data.objects.remove(obj)


def _joined(name: str, plan, objects):
    """One mesh of many, as seen from the plan.

    Blender doesn't keep ``matrix_world`` up to date for hidden objects, which collision is.
    """
    points, faces = [], []
    for obj in objects:
        first = len(points)
        matrix = _from_plan(obj, plan)
        points += [matrix @ v.co for v in obj.data.vertices]
        faces += [[first + v for v in p.vertices] for p in obj.data.polygons]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    return mesh


@contextmanager
def _all_shown(stack):
    """Storeys above the one that is worked on may be hidden."""
    hidden = [(c, c.hide_viewport) for c in stack[1:]]
    for storey, _ in hidden:
        storey.hide_viewport = False
    try:
        yield
    finally:
        for storey, hide in hidden:
            storey.hide_viewport = hide


def _write(path: Path, engine: str) -> None:
    if engine == "GLTF":
        bpy.ops.export_scene.gltf(
            filepath=str(path), export_format="GLB", use_selection=True, export_apply=True
        )
        return
    bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=True,
        object_types={"MESH", "EMPTY"},
        mesh_smooth_type="FACE",
        use_triangles=True,
        use_tspace=True,
        bake_anim=False,
        axis_forward="-Z",
        axis_up="Y",
        # Unity: bake the axis change, so the imported object has no rotation or
        # scale of its own. Unreal converts axes and units itself.
        bake_space_transform=engine == "UNITY",
        apply_scale_options="FBX_SCALE_ALL" if engine == "UNITY" else "FBX_SCALE_NONE",
    )


def _raised(plan) -> float:
    exterior = plan.house_builder_exterior
    return exterior.foundation_height if exterior.foundation != "NONE" else 0.0


def _from_plan(obj, plan):
    """An object's place as seen from the plan that it hangs from, perhaps by way of others."""
    matrix = obj.matrix_basis
    while obj.parent != plan:  # A door frame, or the plan of a storey higher up.
        obj = obj.parent
        matrix = obj.matrix_basis @ matrix
    return matrix


@contextmanager
def _ready_to_export(objects, plan, names, groups):
    """Temporarily show, select, rename and centre a building, then put it all back.

    Every object hangs from the plan, so moving the plan to the origin moves them all.
    ``groups`` has the new parent, which stands at the origin, of some objects.
    """
    layer = bpy.context.view_layer
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    missing = [o.name for o in [plan, *objects] if o.name not in layer.objects]
    if missing:
        raise ValueError(f"Turn on the building's collection before exporting: {missing[0]}")

    layer.update()
    selected = list(bpy.context.selected_objects)
    active = layer.objects.active
    saved = [(o, o.name, o.hide_viewport, o.hide_get()) for o in objects]
    place = plan.matrix_basis.copy()
    # Not as matrices, which would leave tiny differences in the angles.
    parents = [(o, o.parent, o.location.copy(), o.rotation_euler.copy(), o.scale.copy())
               for o in groups]
    try:
        centred = plan.matrix_world.copy()
        centred.translation = (0.0, 0.0, _raised(plan))  # The ground is at zero.
        plan.matrix_world = centred
        places = [centred @ _from_plan(o, plan) for o in groups]
        for (obj, group), matrix in zip(groups.items(), places):
            obj.parent = group
            obj.matrix_basis = matrix
        for obj in selected:
            obj.select_set(False)
        for obj in objects:
            obj.hide_viewport = False
            obj.hide_set(False)
            obj.name = names.get(obj, obj.name)
        layer.update()
        hidden = [o.name for o in objects if not o.visible_get()]
        if hidden:
            raise ValueError(f"Unhide the building's collection before exporting: {hidden[0]}")
        for obj in objects:
            obj.select_set(True)
        yield
    finally:
        plan.matrix_basis = place
        for obj, parent, location, rotation, scale in parents:
            obj.parent = parent
            obj.location, obj.rotation_euler, obj.scale = location, rotation, scale
        for obj, name, hide_viewport, hide in saved:
            obj.select_set(False)
            obj.name = name
            obj.hide_set(hide)
            obj.hide_viewport = hide_viewport
        for obj in selected:
            obj.select_set(True)
        layer.objects.active = active
        layer.update()
