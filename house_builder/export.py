"""Exports a building for a game engine."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import bpy
from mathutils import Matrix

from .drawn import PART_KEY, plan_object
from .meshes import with_role
from .room_split import split_rooms
from .storeys import ground, storeys

ENGINES = (
    ("UNITY", "Unity", "One FBX"),
    ("UNREAL", "Unreal", "One FBX with UCX_ collision"),
    ("GLTF", "glTF", "One GLB, for Godot and others"),
)


def export_building(collection, directory, engine: str = "UNITY",
                    separate_rooms: bool = False) -> Path:
    """Write a building to one file in ``directory``, and return the file.

    With ``separate_rooms`` the inside of every room has objects of its own.
    """
    if engine not in {e[0] for e in ENGINES}:
        raise ValueError(f"Unknown engine: {engine}")
    collection = ground(collection)
    stack = storeys(collection)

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
    others = [o for role in ("STAIRS", "OPENING", "EXTERIOR") for o in every(role)
              if o.data.polygons]  # A vent without a roof has none.
    # Unity's baked axes come out wrong for children of turned objects, so there the
    # leaves stand next to their door frames. They still turn on their hinges.
    loose = leaves if engine == "UNITY" else []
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
        with _ready_to_export([*shown, *others, *leaves, *hulls], source, names, loose):
            _write(path, engine)
    return path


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
        object_types={"MESH"},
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


@contextmanager
def _ready_to_export(objects, plan, names, loose):
    """Temporarily show, select, rename and centre a building, then put it all back.

    Every object hangs from the plan, so moving the plan to the origin moves them all.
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
    parents = [(o, o.parent, o.matrix_basis.copy()) for o in loose]
    try:
        for obj, parent, matrix in parents:
            obj.parent = plan
            above = parent.parent  # The storey's plan, or the building's own.
            level = above.matrix_basis if above != plan else Matrix.Identity(4)
            obj.matrix_basis = level @ parent.matrix_basis @ matrix
        centred = plan.matrix_world.copy()
        centred.translation = (0.0, 0.0, _raised(plan))  # The ground is at zero.
        plan.matrix_world = centred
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
        for obj, parent, matrix in parents:
            obj.parent = parent
            obj.matrix_basis = matrix
        for obj, name, hide_viewport, hide in saved:
            obj.select_set(False)
            obj.name = name
            obj.hide_set(hide)
            obj.hide_viewport = hide_viewport
        for obj in selected:
            obj.select_set(True)
        layer.objects.active = active
        layer.update()
