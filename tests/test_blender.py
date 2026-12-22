"""Runs inside Blender's Python module (pip install bpy)."""

import json
import struct
import sys
from pathlib import Path

import pytest

bpy = pytest.importorskip("bpy")

import house_builder  # noqa: E402
from house_builder.builder import build_house, find_house, house_objects, rebuild_house  # noqa: E402
from house_builder.export import export_house  # noqa: E402
from house_builder.params import HouseParams  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))


@pytest.fixture(autouse=True)
def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


@pytest.fixture
def addon():
    house_builder.register()
    yield bpy.context.scene.house_builder
    house_builder.unregister()


def names(objects):
    return sorted(o.name for o in objects)


def world_size(obj):
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    return [max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)]


def test_build_makes_valid_meshes():
    house = build_house(HouseParams(floors=2))
    assert names(house.objects) == [
        "House_Collision_00", "House_Collision_01", "House_LOD0", "House_LOD1", "House_LOD2",
    ]
    for obj in house.objects:
        assert not obj.data.validate(verbose=True)
    lod0 = bpy.data.objects["House_LOD0"]
    assert [l.name for l in lod0.data.uv_layers] == ["UVMap", "Lightmap"]
    assert len(lod0.data.materials) == 6
    assert not any(p.use_smooth for p in lod0.data.polygons)


def test_houses_share_materials_and_get_unique_names():
    build_house(HouseParams())
    second = build_house(HouseParams())
    assert len(bpy.data.materials) == 6
    assert house_objects(second, "LOD0")[0].name == "House.001_LOD0"


def test_rebuild_keeps_name_place_and_other_objects():
    house = build_house(HouseParams(), location=(5, 0, 0))
    lamp = bpy.data.objects.new("Lamp", None)
    house.objects.link(lamp)
    rebuild_house(house, HouseParams(floors=3))
    lod0 = bpy.data.objects["House_LOD0"]
    assert tuple(lod0.location) == (5, 0, 0)
    assert world_size(lod0)[2] > 9
    assert "Lamp" in house.objects
    assert len(house.objects) == 6 and len(bpy.data.meshes) == 5
    assert len(bpy.data.collections) == 1


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL", "GLTF"])
def test_export_round_trip(tmp_path, engine):
    house = build_house(HouseParams(), location=(5, 3, 0))
    bpy.context.view_layer.update()
    lod0 = bpy.data.objects["House_LOD0"]
    lod0.select_set(True)
    size = world_size(lod0)
    before = [(o.name, o.hide_viewport, tuple(o.location)) for o in house.objects]
    paths = export_house(house, tmp_path, engine)
    after = [(o.name, o.hide_viewport, tuple(o.location)) for o in house.objects]
    assert before == after and bpy.context.selected_objects == [lod0]

    expected = {
        "UNITY": ["House.fbx"],
        "UNREAL": ["House_LOD0.fbx", "House_LOD1.fbx", "House_LOD2.fbx"],
        "GLTF": ["House.glb"],
    }[engine]
    assert [p.name for p in paths] == expected

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if engine == "GLTF":
        bpy.ops.import_scene.gltf(filepath=str(paths[0]))
    else:
        bpy.ops.import_scene.fbx(filepath=str(paths[0]))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if engine == "UNREAL":
        assert names(meshes) == ["House_LOD0", "UCX_House_LOD0_00", "UCX_House_LOD0_01"]
    else:
        assert names(meshes) == [
            "House_Collision_00", "House_Collision_01",
            "House_LOD0", "House_LOD1", "House_LOD2",
        ]
    bpy.context.view_layer.update()
    back = bpy.data.objects["House_LOD0"]
    assert world_size(back) == pytest.approx(size, abs=1e-3)
    assert back.matrix_world.translation.length < 1e-4
    assert len(back.data.uv_layers) == 2 and len(back.data.materials) == 6


def test_glb_has_both_uv_sets(tmp_path):
    path = export_house(build_house(HouseParams()), tmp_path, "GLTF")[0]
    raw = path.read_bytes()
    document = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    lod0 = next(m for m in document["meshes"] if m["name"] == "House_LOD0")
    assert all({"TEXCOORD_0", "TEXCOORD_1"} <= set(p["attributes"]) for p in lod0["primitives"])


def test_addon_buttons(addon, tmp_path):
    ops = bpy.ops.house_builder
    assert not ops.update.poll()
    assert ops.create() == {"FINISHED"}
    house = find_house(bpy.context.active_object)
    assert ops.randomize() == {"FINISHED"} and addon.seed == 2
    assert ops.update() == {"FINISHED"}
    assert json.loads(house["house_builder_params"])["width"] == pytest.approx(addon.width)
    width = addon.width
    addon.width = 12
    assert ops.load() == {"FINISHED"} and addon.width == pytest.approx(width)
    with pytest.raises(RuntimeError, match="Save the .blend"):
        ops.export()
    addon.directory = str(tmp_path)
    assert ops.export() == {"FINISHED"}
    assert (tmp_path / "House.fbx").exists()
    addon.door_height = 3.0
    with pytest.raises(RuntimeError, match="Door Height"):
        ops.create()
    assert len(bpy.data.collections) == 1


def test_command_line(tmp_path):
    import generate

    generate.main(["--seed", "3", "--count", "2", "--no-chimney", "--out", str(tmp_path)])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["House_003.fbx", "House_004.fbx"]
