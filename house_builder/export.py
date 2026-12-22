"""Exports a generated house or a drawn building for a game engine."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import bpy

from .builder import house_objects
from .drawn import PART_KEY

ENGINES = (
    ("UNITY", "Unity", "One FBX. Unity builds the LOD Group from the _LOD names"),
    ("UNREAL", "Unreal", "One FBX per LOD. The LOD0 file carries UCX_ collision"),
    ("GLTF", "glTF", "One GLB with every LOD and collision mesh, for Godot and others"),
)


def export_house(collection, directory, engine: str = "UNITY") -> list[Path]:
    """Write the house to ``directory`` and return the files written."""
    lods = house_objects(collection, "LOD")
    hulls = house_objects(collection, "COLLISION")
    if not lods or lods[0]["house_builder_role"] != "LOD0":
        raise ValueError(f"{collection.name} has no LOD0 mesh to export")
    path = _target(collection, directory, engine)

    if engine == "UNREAL":
        # Unreal matches collision to a mesh by the name after UCX_.
        names = {h: f"UCX_{lods[0].name}_{i:02d}" for i, h in enumerate(hulls)}
        jobs = [(path.with_name(f"{path.stem}_LOD0.fbx"), [lods[0], *hulls])]
        jobs += [
            (path.with_name(f"{path.stem}_LOD{i}.fbx"), [o]) for i, o in enumerate(lods) if i
        ]
    else:
        names = {}
        jobs = [(path, lods + hulls)]
    return _export(jobs, lods + hulls, lods[0], names, engine)


def export_building(collection, directory, engine: str = "UNITY") -> list[Path]:
    """Write a drawn building to one file in ``directory``, with its collision."""
    parts = house_objects(collection, "PART")
    hulls = house_objects(collection, "COLLISION")
    if not parts:
        raise ValueError(f"{collection.name} has no walls to export")
    path = _target(collection, directory, engine)
    names = {}
    if engine == "UNREAL":
        by_part = {p[PART_KEY]: p.name for p in parts}
        for i, hull in enumerate(hulls):
            if hull[PART_KEY] in by_part:
                names[hull] = f"UCX_{by_part[hull[PART_KEY]]}_{i:02d}"
    return _export([(path, parts + hulls)], parts + hulls, parts[0], names, engine)


def _target(collection, directory, engine) -> Path:
    if engine not in {e[0] for e in ENGINES}:
        raise ValueError(f"Unknown engine: {engine}")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    suffix = "glb" if engine == "GLTF" else "fbx"
    return directory / f"{bpy.path.clean_name(collection.name)}.{suffix}"


def _export(jobs, everything, reference, names, engine) -> list[Path]:
    with _ready_to_export(everything, reference, names):
        for path, objects in jobs:
            for obj in everything:
                obj.select_set(obj in objects)
            _write(path, engine)
    return [path for path, _ in jobs]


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
def _ready_to_export(objects, reference, names):
    """Temporarily show, select, rename and centre objects, then put it all back.

    Every object gets the reference's rotation and scale, so the LODs still line
    up if only the visible one was edited.
    """
    layer = bpy.context.view_layer
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    missing = [o.name for o in objects if o.name not in layer.objects]
    if missing:
        raise ValueError(f"Turn on the building's collection before exporting: {missing[0]}")

    layer.update()
    selected = list(bpy.context.selected_objects)
    active = layer.objects.active
    saved = [(o, o.name, o.matrix_basis.copy(), o.hide_viewport, o.hide_get()) for o in objects]
    centred = reference.matrix_world.copy()
    centred.translation = (0.0, 0.0, 0.0)
    try:
        for obj in selected:
            obj.select_set(False)
        for obj in objects:
            obj.hide_viewport = False
            obj.hide_set(False)
            obj.matrix_world = centred
            obj.name = names.get(obj, obj.name)
        layer.update()
        hidden = [o.name for o in objects if not o.visible_get()]
        if hidden:
            raise ValueError(f"Unhide the building's collection before exporting: {hidden[0]}")
        yield
    finally:
        for obj, name, matrix, hide_viewport, hide in saved:
            obj.select_set(False)
            obj.name = name
            obj.matrix_basis = matrix
            obj.hide_set(hide)
            obj.hide_viewport = hide_viewport
        for obj in selected:
            obj.select_set(True)
        layer.objects.active = active
