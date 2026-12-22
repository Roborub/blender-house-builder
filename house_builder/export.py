"""Exports a building for a game engine."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import bpy

from .drawn import PART_KEY, plan_object
from .meshes import with_role

ENGINES = (
    ("UNITY", "Unity", "One FBX"),
    ("UNREAL", "Unreal", "One FBX with UCX_ collision"),
    ("GLTF", "glTF", "One GLB, for Godot and others"),
)


def export_building(collection, directory, engine: str = "UNITY") -> Path:
    """Write a building to one file in ``directory``, and return the file."""
    if engine not in {e[0] for e in ENGINES}:
        raise ValueError(f"Unknown engine: {engine}")
    parts = with_role(collection, "PART")
    hulls = with_role(collection, "COLLISION")
    if not parts:
        raise ValueError(f"{collection.name} has no walls to export")
    names = {}
    if engine == "UNREAL":
        # Unreal matches collision to a mesh by the name after UCX_.
        by_part = {p[PART_KEY]: p.name for p in parts}
        for i, hull in enumerate(hulls):
            if hull[PART_KEY] in by_part:
                names[hull] = f"UCX_{by_part[hull[PART_KEY]]}_{i:02d}"
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    suffix = "glb" if engine == "GLTF" else "fbx"
    path = directory / f"{bpy.path.clean_name(collection.name)}.{suffix}"
    leaves = with_role(collection, "LEAF")
    everything = parts + with_role(collection, "OPENING") + leaves + hulls
    # Unity's baked axes come out wrong for children of turned objects, so there the
    # leaves stand next to their door frames. They still turn on their hinges.
    loose = leaves if engine == "UNITY" else []
    with _ready_to_export(everything, plan_object(collection), names, loose):
        _write(path, engine)
    return path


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
            obj.matrix_basis = parent.matrix_basis @ matrix
        centred = plan.matrix_world.copy()
        centred.translation = (0.0, 0.0, 0.0)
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
