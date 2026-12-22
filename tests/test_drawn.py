"""Drawn buildings inside Blender's Python module (pip install bpy)."""

import pytest

bpy = pytest.importorskip("bpy")

import bmesh  # noqa: E402
from mathutils import Matrix  # noqa: E402

from house_builder.builder import house_objects  # noqa: E402
from house_builder.drawn import (  # noqa: E402
    find_building, new_building, plan_object, read_plan, rebuild, remove_building,
)
from house_builder.export import export_building  # noqa: E402
from test_blender import addon, empty_scene, names, world_size  # noqa: E402, F401
from test_plan import ELL, SQUARE, draw  # noqa: E402

PARTS = ["Building_Ceiling", "Building_Floor", "Building_Roof", "Building_Trim", "Building_Walls"]


@pytest.fixture
def building(addon):  # noqa: F811
    collection = new_building(Matrix.Translation((5, 3, 0)))
    rebuild(collection, draw(SQUARE))
    bpy.context.view_layer.objects.active = plan_object(collection)
    plan_object(collection).select_set(True)
    bpy.context.view_layer.update()
    return collection


def parts(collection):
    return {o["house_builder_part"]: o for o in house_objects(collection, "PART")}


def test_building_objects(building):
    assert names(house_objects(building, "PART")) == PARTS
    assert len(house_objects(building, "COLLISION")) == 5
    for obj in building.objects:
        assert not obj.data.validate(verbose=True)
    walls = parts(building)["Walls"]
    assert [l.name for l in walls.data.uv_layers] == ["UVMap", "Lightmap"]
    assert world_size(walls) == pytest.approx([4.15, 4.15, 2.85], abs=1e-4)
    assert tuple(walls.matrix_world.translation) == (5, 3, 0)
    assert find_building(walls) == building


def test_plan_survives_storage(building):
    plan = draw(ELL)
    plan.add_wall((3, 0), (3, 3), 1.2, 0.1)
    rebuild(building, plan)

    def walls(p):
        return sorted((*p.ends(w), w.height, w.thickness) for w in p.walls)

    assert walls(read_plan(plan_object(building))) == walls(plan)


def test_settings_apply_at_once(building):
    source = plan_object(building)
    roof = parts(building)["Roof"]
    source.house_builder.roof = "FLAT"
    assert parts(building)["Roof"] == roof and len(roof.data.materials) == 2
    assert max(v.co.z for v in roof.data.vertices) == pytest.approx(2.9)
    source.house_builder.roof = "NONE"
    source.house_builder.crown_trim = "NONE"
    assert "Roof" not in parts(building)
    source.house_builder.show_roof = False
    assert parts(building)["Ceiling"].hide_viewport
    source.house_builder.show_roof = True
    assert not parts(building)["Ceiling"].hide_viewport
    # No leftovers from the rebuilds.
    assert len(bpy.data.meshes) == len(building.objects)


def test_new_buildings_start_with_the_scene_settings(building):
    bpy.context.scene.house_builder_new.roof = "GABLE"
    assert plan_object(building).house_builder.roof == "HIP"
    second = new_building(Matrix())
    assert plan_object(second).house_builder.roof == "GABLE"
    remove_building(second)
    assert len(bpy.data.collections) == 1


def test_editing_points(building):
    ops = bpy.ops.house_builder
    ops.edit_plan()
    source = plan_object(building)
    assert source.mode == "EDIT"
    bm = bmesh.from_edit_mesh(source.data)
    for v in bm.verts:
        if v.co.x > 3:
            v.co.x = 6
    # A wall without a size, across the room.
    bm.edges.new((bm.verts.new((3, -1, 0)), bm.verts.new((3, 5, 0))))
    assert len(read_plan(source).walls) == 9  # Unfinished edits are visible.
    ops.edit_plan()
    assert source.mode == "OBJECT"
    assert len(parts(building)["Floor"].data.polygons) == 2
    assert {w.height for w in read_plan(source).walls} == {2.7}


def test_resizing_walls(building):
    settings = bpy.context.scene.house_builder_wall
    settings.wall_height, settings.wall_thickness = 3.0, 0.2
    bpy.ops.house_builder.resize_walls()
    walls = read_plan(plan_object(building)).walls
    assert {(w.height, w.thickness) for w in walls} == {(3.0, 0.2)}

    bpy.ops.house_builder.edit_plan()
    bm = bmesh.from_edit_mesh(plan_object(building).data)
    bm.edges.ensure_lookup_table()
    for v in bm.verts:
        v.select = False
    bm.select_flush(False)
    bm.edges[0].select_set(True)
    settings.wall_height = 1.0
    bpy.ops.house_builder.resize_walls()
    bpy.ops.house_builder.edit_plan()
    heights = sorted(w.height for w in read_plan(plan_object(building)).walls)
    assert heights == [1.0, 3.0, 3.0, 3.0]


def test_bad_edits_leave_the_building_alone(building):
    before = [len(o.data.vertices) for o in building.objects]
    with pytest.raises(ValueError, match="too short"):
        rebuild(building, draw([(0, 0), (0.1, 0), (0.1, 4), (0, 4)], thickness=0.3))
    assert before == [len(o.data.vertices) for o in building.objects]


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL", "GLTF"])
def test_export_round_trip(building, tmp_path, engine):
    source = plan_object(building)
    source.house_builder.show_roof = False
    before = [(o.name, o.hide_viewport, o.matrix_basis.copy()) for o in building.objects]
    paths = export_building(building, tmp_path, engine)
    assert before == [(o.name, o.hide_viewport, o.matrix_basis) for o in building.objects]
    assert [p.name for p in paths] == ["Building.glb" if engine == "GLTF" else "Building.fbx"]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if engine == "GLTF":
        bpy.ops.import_scene.gltf(filepath=str(paths[0]))
    else:
        bpy.ops.import_scene.fbx(filepath=str(paths[0]))
    meshes = names(o for o in bpy.data.objects if o.type == "MESH")
    hulls = [f"Building_Collision_{i:02d}" for i in range(5)]
    if engine == "UNREAL":
        hulls = ["UCX_Building_Floor_04", *(f"UCX_Building_Walls_{i:02d}" for i in range(4))]
    assert meshes == sorted(PARTS + hulls)
    bpy.context.view_layer.update()
    walls = bpy.data.objects["Building_Walls"]
    assert world_size(walls) == pytest.approx([4.15, 4.15, 2.85], abs=1e-3)
    assert walls.matrix_world.translation.length < 1e-4


def test_export_button(building, tmp_path):
    bpy.context.scene.house_builder.directory = str(tmp_path)
    assert bpy.ops.house_builder.export_building() == {"FINISHED"}
    assert (tmp_path / "Building.fbx").exists()
    assert not bpy.ops.house_builder.update.poll()  # Not a generated house.
