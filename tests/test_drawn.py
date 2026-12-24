"""Drawn buildings inside Blender's Python module (pip install bpy)."""

from dataclasses import replace

import pytest

bpy = pytest.importorskip("bpy")

import bmesh  # noqa: E402
from mathutils import Matrix  # noqa: E402

import house_builder  # noqa: E402
from house_builder import icons, opening_objects, opening_ui, room_records  # noqa: E402
from house_builder.drawn import (  # noqa: E402
    ROOF_FAILED, add_storey, find_building, layout_of, new_building, own_roof, plan_object, read_plan,
    rebuild, remove_building,
)
from house_builder.export import export_building  # noqa: E402
from house_builder.meshes import with_role  # noqa: E402
from house_builder.opening_params import DESIGNS, DOOR, WINDOW, design  # noqa: E402
from house_builder.openings import Opening, place  # noqa: E402
from house_builder.shape import sheets_of, with_cut, with_heights  # noqa: E402
from test_plan import ELL, SQUARE, draw  # noqa: E402

PARTS = [f"Building_{name}" for name in (
    "Ceiling", "ExteriorWalls", "Floor", "Foundation", "Roof", "RoofTrim", "Trim", "Walls")]


@pytest.fixture
def addon():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    house_builder.register()
    yield
    house_builder.unregister()


def names(objects):
    return sorted(o.name for o in objects)


def world_size(obj):
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    return [max(p[i] for p in points) - min(p[i] for p in points) for i in range(3)]


def world_box(obj):
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    return [f(p[i] for p in points) for f in (min, max) for i in range(3)]


@pytest.fixture
def building(addon):
    collection = new_building(Matrix.Translation((5, 3, 0)))
    rebuild(collection, draw(SQUARE))
    bpy.context.view_layer.objects.active = plan_object(collection)
    plan_object(collection).select_set(True)
    bpy.context.view_layer.update()
    return collection


def parts(collection):
    return {o["house_builder_part"]: o for o in with_role(collection, "PART")}


def test_building_objects(building):
    assert names(with_role(building, "PART")) == PARTS
    assert len(with_role(building, "COLLISION")) == 11
    for obj in building.objects:
        assert not obj.data.validate(verbose=True)
    assert all(len(o.data.materials) == 1 for o in with_role(building, "PART"))
    walls = parts(building)["ExteriorWalls"]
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
    assert parts(building)["Roof"] == roof and len(roof.data.materials) == 1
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
    path = export_building(building, tmp_path, engine)
    assert before == [(o.name, o.hide_viewport, o.matrix_basis) for o in building.objects]
    assert path.name == ("Building.glb" if engine == "GLTF" else "Building.fbx")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    if engine == "GLTF":
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        bpy.ops.import_scene.fbx(filepath=str(path))
    meshes = names(o for o in bpy.data.objects if o.type == "MESH")
    hulls = [f"Building_Collision_{i:02d}" for i in range(11)]
    if engine == "UNREAL":
        hulls = [f"UCX_Building_Walls_{i:02d}" for i in range(4)]
        hulls += ["UCX_Building_Floor_04", "UCX_Building_Foundation_05",
                  "UCX_Building_Ceiling_06"]
        hulls += [f"UCX_Building_Roof_{i:02d}" for i in range(7, 11)]
    if engine == "UNITY":
        hulls = ["Building_Collision"]
    assert meshes == sorted(PARTS + hulls)
    bpy.context.view_layer.update()
    walls = bpy.data.objects["Building_ExteriorWalls"]
    assert world_size(walls) == pytest.approx([4.15, 4.15, 2.85], abs=1e-3)
    # The ground is at the file's origin.
    assert tuple(walls.matrix_world.translation) == pytest.approx((0, 0, 0.45), abs=1e-4)
    assert world_box(bpy.data.objects["Building_Foundation"])[2] == pytest.approx(0, abs=1e-4)


def test_export_button(building, tmp_path):
    bpy.context.scene.house_builder.directory = str(tmp_path)
    assert bpy.ops.house_builder.export_building() == {"FINISHED"}
    assert (tmp_path / "Building.fbx").exists()


# Doors and windows


def add(collection, kind, name, point, front):
    obj = opening_objects.create(
        collection, plan_object(collection), Opening(design(kind, name), point, front), name
    )
    rebuild(collection)
    bpy.context.view_layer.update()
    return obj


@pytest.fixture
def window(building):
    return add(building, WINDOW, "COTTAGE", (2, 0), (0, -1))


@pytest.fixture
def door(building):
    return add(building, DOOR, "SIX_PANEL", (4, 1.5), (1, 0))


def wall_faces(building):
    return len(parts(building)["Walls"].data.polygons)


def test_a_window_sits_in_its_hole(building):
    before = wall_faces(building)
    window = add(building, WINDOW, "COTTAGE", (2, 0), (0, -1))
    assert wall_faces(building) > before
    x0, y0, z0, x1, y1, z1 = world_box(window)
    assert ((x0 + x1) / 2, (z0 + z1) / 2) == pytest.approx((7, 1.5), abs=0.05)
    assert y0 < 3 - 0.075 and y1 > 3 + 0.075  # Trim stands out on both sides.
    assert [l.name for l in window.data.uv_layers] == ["UVMap", "Lightmap"]
    assert not window[opening_objects.PROBLEM_KEY]
    for obj in building.objects:
        assert not obj.data.validate(verbose=True)
    opening_objects.delete(window)
    rebuild(building)
    assert wall_faces(building) == before
    assert len(bpy.data.meshes) == len(building.objects)


def test_doors_turn_on_their_hinges(building, door):
    leaf, = opening_objects.leaves_of(door)
    bpy.context.view_layer.update()
    closed = world_box(leaf)
    door.house_builder_door.open_angle = 90
    bpy.context.view_layer.update()
    leaf, = opening_objects.leaves_of(door)
    opened = world_box(leaf)
    assert closed[4] - closed[1] == pytest.approx(opened[3] - opened[0], abs=0.02)
    door.house_builder_door.leaves = 2
    assert len(opening_objects.leaves_of(door)) == 2
    door.house_builder_door.face = "NONE"
    assert opening_objects.leaves_of(door) == []
    assert opening_objects.find_opening(door) == door


def test_window_settings_apply_at_once(building, window):
    settings = window.house_builder_window
    settings.width = 1.6
    assert max(v.co.x for v in window.data.vertices) > 0.8
    settings.bottom = 0.5
    assert window.location.z == pytest.approx(0.5)
    settings.position = 1.2
    assert tuple(window.location.xy) == pytest.approx((1.2, 0))
    settings.design = "ROUND"
    assert settings.shape == "ROUND" and settings.bottom == pytest.approx(0.5)
    faces = wall_faces(building)
    settings.height = 5
    assert "taller" in window[opening_objects.PROBLEM_KEY] and wall_faces(building) < faces


def test_overlapping_windows_leave_the_older_hole(building, window):
    second = add(building, WINDOW, "PICTURE", (2.4, 0), (0, -1))
    assert second[opening_objects.PROBLEM_KEY] and not window[opening_objects.PROBLEM_KEY]
    window.house_builder_window.bar_width = 0.03  # Now that one is being changed.
    assert window[opening_objects.PROBLEM_KEY] and not second[opening_objects.PROBLEM_KEY]


def test_openings_follow_edited_walls(building, window, door):
    bpy.ops.house_builder.edit_plan()
    source = plan_object(building)
    bm = bmesh.from_edit_mesh(source.data)
    for v in bm.verts:
        v.co.y += -2 if v.co.y < 1 else 0
        v.co.x += 2 if v.co.x > 3 else 0
    window.house_builder_window.width = 1.0  # A change in the middle of the edit.
    bpy.ops.house_builder.edit_plan()
    assert tuple(window.location.xy) == pytest.approx((3, -2))
    assert door.location.x == pytest.approx(6)
    assert not window[opening_objects.PROBLEM_KEY] and not door[opening_objects.PROBLEM_KEY]

    bpy.ops.house_builder.edit_plan()
    bm = bmesh.from_edit_mesh(source.data)
    bm.edges.remove(next(e for e in bm.edges if all(v.co.y < 0 for v in e.verts)))
    bpy.ops.house_builder.edit_plan()
    assert opening_objects.objects_of(building) == [door]


def test_turning_a_door_around(building, door):
    bpy.context.view_layer.objects.active = opening_objects.leaves_of(door)[0]
    before = opening_objects.read(door).front
    bpy.ops.house_builder.flip_opening()
    after = opening_objects.read(door).front
    assert before == pytest.approx((1, 0), abs=1e-6) and after == pytest.approx((-1, 0), abs=1e-6)


@pytest.mark.parametrize("part", ["window", "leaf"])
def test_deleting_by_hand_closes_the_wall(building, window, door, part):
    faces = wall_faces(building)
    obj = window if part == "window" else opening_objects.leaves_of(door)[0]
    left = door if part == "window" else window
    bpy.data.objects.remove(obj)
    opening_ui.close_holes()
    assert wall_faces(building) < faces
    assert opening_objects.objects_of(building) == [left]
    opening_ui.close_holes()


def test_snapshots_bring_openings_back(building, window, door):
    saved = opening_objects.snapshot(building)
    faces = wall_faces(building)
    window.house_builder_window.design = "ARCHED"
    opening_objects.delete(door)
    opening_objects.restore(building, plan_object(building), saved)
    rebuild(building)
    assert opening_objects.snapshot(building) == saved and wall_faces(building) == faces


def test_drafts_end_up_like_full_builds(building, window):
    window.house_builder_window.width = 1.1
    full = [len(o.data.vertices) for o in with_role(building, "")]
    rebuild(building, draft=True)
    assert not window.data.uv_layers
    rebuild(building)
    assert len(window.data.uv_layers) == 2
    assert full == [len(o.data.vertices) for o in with_role(building, "")]


@pytest.mark.parametrize("engine", ["UNITY", "UNREAL", "GLTF"])
def test_exported_doors_stay_in_place(building, window, door, tmp_path, engine):
    door.house_builder_door.open_angle = 30
    bpy.context.view_layer.update()
    exported = [window, door, *opening_objects.leaves_of(door)]
    expected = {
        o.name: [v - s for v, s in zip(world_box(o), (5, 3, -0.45) * 2)] for o in exported
    }
    path = export_building(building, tmp_path, engine)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if engine == "GLTF":
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        bpy.ops.import_scene.fbx(filepath=str(path))
    bpy.context.view_layer.update()
    for name, box in expected.items():
        assert world_box(bpy.data.objects[name]) == pytest.approx(box, abs=1e-3), name


@pytest.mark.parametrize("kind", [DOOR, WINDOW])
def test_design_pictures_differ(kind):
    pictures = [icons.picture(p, 48).tobytes() for _, _, _, p in DESIGNS[kind]]
    assert len(set(pictures)) == len(pictures)


def test_curves_are_stored_with_the_plan(building, window):
    from house_builder.plan import Layout

    source = plan_object(building)
    plan = read_plan(source)
    corner = plan.points.index((4, 0))
    plan.curves[corner] = 1.0
    faces = wall_faces(building)
    rebuild(building, plan)
    again = read_plan(source)
    assert [again.points[i] for i in again.curves] == [(4, 0)] and wall_faces(building) > faces + 20
    assert window.location.x == pytest.approx(2)
    assert not window[opening_objects.PROBLEM_KEY]
    source.house_builder.curve_steps = 4
    assert len(next(iter(Layout(read_plan(source)).curves.values()))) == 4

    # The window keeps its place on a wall that starts at the curve.
    position = window.house_builder_window.position
    bpy.ops.house_builder.edit_plan()
    bpy.ops.house_builder.edit_plan()
    assert window.house_builder_window.position == pytest.approx(position)
    window.house_builder_window.position = position + 0.2
    assert window.location.x == pytest.approx(2.2) or window.location.x == pytest.approx(1.8)
    plan = read_plan(source)
    plan.curves = {i: 3.0 for i in plan.curves}
    rebuild(building, plan)
    assert "straight" in window[opening_objects.PROBLEM_KEY]


def test_rooms_have_their_own_settings(building):
    from house_builder import room_records

    source = plan_object(building)
    settings = source.house_builder
    assert [r.name for r in settings.rooms] == ["Room 1"] and settings.room_scope == "ALL"
    plan = read_plan(source)
    plan.add_wall((0, 1.5), (4, 1.5), 2.7, 0.15)
    settings.rooms[0].name = "Kitchen"
    settings.base_trim = "BASEBOARD"
    rebuild(building, plan)
    assert [r.name for r in settings.rooms] == ["Kitchen", "Room 1"]
    assert {r.base_trim for r in settings.rooms} == {"BASEBOARD"}

    # Picking a room in the list turns to its settings. They change nothing else.
    settings.active_room = 1
    assert settings.room_scope == "ONE" and room_records.active(settings).name == "Room 1"
    faces = len(parts(building)["Floor"].data.polygons)
    settings.rooms[1].floor = False
    assert len(parts(building)["Floor"].data.polygons) == faces - 1
    settings.rooms[1].roof = "NONE"
    small = world_size(parts(building)["Roof"])
    assert settings.rooms[0].floor and settings.floor and settings.roof == "HIP"
    settings.roof = "FLAT"
    assert {r.roof for r in settings.rooms} == {"FLAT"}
    assert max(world_size(parts(building)["Roof"])[:2]) > min(small[:2]) + 1

    # They stay with their room when walls change, and also through Edit Points.
    plan = read_plan(source)
    plan.add_wall((10, 0), (12, 0), 2.7, 0.15)
    rebuild(building, plan)
    assert [(r.name, r.floor) for r in settings.rooms] == [("Kitchen", True), ("Room 1", False)]
    middle = [sum(c) / 4 for c in zip(*room_records.outline(settings.rooms[1]))]
    assert room_records.room_at(settings, middle) == 1
    assert room_records.room_at(settings, (50, 50)) is None

    # The room is gone when it opens up.
    plan = draw(SQUARE)
    plan.walls.pop()
    rebuild(building, plan)
    assert not settings.rooms and settings.room_scope == "ALL"


def test_storeys(building, tmp_path):
    from house_builder.storeys import storeys

    add = bpy.ops.house_builder.add_storey
    source = plan_object(building)
    height = world_box(parts(building)["Roof"])[5]
    assert add() == {"FINISHED"} and add() == {"FINISHED"}
    first, second, third = storeys(building)
    assert first == building and find_building(bpy.context.active_object) == third
    assert [plan_object(s).location.z for s in (second, third)] == pytest.approx([3.0, 6.0])
    # Only the top has a roof, and it moved up by two storeys.
    assert ["Roof" in parts(s) for s in (first, second, third)] == [False, False, True]
    bpy.context.view_layer.update()
    assert world_box(parts(third)["Roof"])[5] == pytest.approx(height + 6)
    # Outside walls meet the ones below.
    assert world_box(parts(second)["ExteriorWalls"])[2] == pytest.approx(2.7)

    # Going down hides what is above and opens the ceiling.
    bpy.ops.house_builder.go_to_storey(index=0)
    assert second.hide_viewport and third.hide_viewport
    assert parts(first)["Ceiling"].hide_viewport and not parts(first)["Walls"].hide_viewport
    source.house_builder.show_above = True
    assert not second.hide_viewport and not parts(first)["Ceiling"].hide_viewport
    source.house_builder.show_above = False

    # The export has every storey, also hidden ones, and leaves the scene as it was.
    path = export_building(building, tmp_path, "UNITY")
    assert second.hide_viewport
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=str(path))
    new = [o for o in bpy.data.objects if o not in before]
    assert max(world_box(o)[5] for o in new) == pytest.approx(height + 6 + 0.45, abs=1e-3)
    for o in new:
        bpy.data.objects.remove(o)
    bpy.context.view_layer.objects.active = source

    # A smaller storey leaves a roof beside it, and higher walls lift it.
    rebuild(third, draw([(0, 0), (2, 0), (2, 3), (0, 3)]))
    assert "Roof" in parts(second)
    plan = read_plan(source)
    for i in range(4):
        plan = plan.resized(i, 3.5, 0.15)
    rebuild(first, plan)
    assert plan_object(third).location.z == pytest.approx(6.8)

    # Rooms are kept by storey. Removing one lets the others down.
    assert len(plan_object(second).house_builder.rooms) == 1
    name = third.name
    bpy.ops.house_builder.remove_storey(index=1)
    assert [s.name for s in storeys(building)] == [building.name, name]
    assert plan_object(third).location.z == pytest.approx(3.8)
    assert "Roof" in parts(building)
    remove_building(building)
    assert not bpy.data.objects


def test_a_storey_keeps_only_the_outside_walls(building):
    from house_builder.storeys import storeys

    plan = draw(SQUARE)
    plan.add_wall((0, 1.5), (4, 1.5), 2.7, 0.15)
    plan.add_wall((4, 2), (9, 2), 2.7, 0.15)
    plan.add_wall((2, 0), (2, 1), 2.7, 0.15)
    plan.curves[plan.points.index((4, 0))] = 1.0
    rebuild(building, plan)
    bpy.ops.house_builder.add_storey()
    upper = read_plan(plan_object(storeys(building)[1]))
    assert len(plan_object(storeys(building)[1]).house_builder.rooms) == 1
    assert max(p[0] for p in upper.points) == 4 and len(upper.walls) == 4
    assert list(upper.curves.values()) == [1.0]


def test_stairs_open_the_floor_above(building, tmp_path):
    from house_builder import stair_objects
    from house_builder.stair_params import StairParams
    from house_builder.storeys import storeys

    source = plan_object(building)
    rebuild(building, draw([(0, 0), (6, 0), (6, 6), (0, 6)]))
    bpy.ops.house_builder.add_storey()
    first, second = storeys(building)

    def floor_faces():
        return len(parts(second)["Floor"].data.polygons)

    before = floor_faces()
    stairs = stair_objects.create(first, source, StairParams(), (2, 0.5), 0.0)
    rebuild(first)
    assert floor_faces() > before and len(parts(first)["Ceiling"].data.polygons) > 1
    assert world_size(stairs)[2] == pytest.approx(3 + 0.95)
    hulls = with_role(first, "COLLISION_STAIRS")
    assert len(hulls) == 10  # A ramp, three pieces of railing on each side and three above.
    assert max(v.co.z for o in hulls for v in o.data.vertices) == pytest.approx(3 + 0.95)

    # Higher walls make them longer.
    plan = read_plan(source)
    for i in range(4):
        plan = plan.resized(i, 3.2, 0.15)
    rebuild(first, plan)
    assert world_size(stairs)[2] == pytest.approx(3.5 + 0.95)
    stairs.house_builder_stairs.shape = "SPIRAL"
    assert len(with_role(first, "COLLISION_STAIRS")) > 10

    for engine in ("UNITY", "UNREAL", "GLTF"):
        old = set(bpy.data.objects)
        path = export_building(second, tmp_path / engine, engine)
        if path.suffix == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        else:
            bpy.ops.import_scene.gltf(filepath=str(path))
        new = [o for o in bpy.data.objects if o not in old]
        assert any("Stairs" in o.name and "Collision" not in o.name for o in new)
        if engine == "UNREAL":
            assert any(o.name.startswith("UCX_Building_Stairs") for o in new)
        for o in new:
            bpy.data.objects.remove(o)

    # Deleting them by hand closes the floor again.
    bpy.data.objects.remove(stairs)
    opening_ui.close_holes()
    assert floor_faces() == before and not with_role(first, "COLLISION_STAIRS")


def test_supports_reach_the_ground(building):
    from house_builder.storeys import storeys

    bpy.ops.house_builder.add_storey()
    bpy.ops.house_builder.add_storey()
    first, second, third = storeys(building)
    rebuild(third, draw([(0, -2), (4, -2), (4, 3), (0, 3)]))
    plan_object(third).house_builder.support = "PILLARS"
    bpy.context.view_layer.update()
    box = world_box(parts(third)["Supports"])
    assert box[2] == pytest.approx(-0.45) and box[5] == pytest.approx(5.7)
    assert [o for o in with_role(third, "COLLISION") if o["house_builder_part"] == "Supports"]
    # Now they stand on the storey in between.
    rebuild(first, draw([(0, -3), (4, -3), (4, 3), (0, 3)]))
    assert world_box(parts(third)["Supports"])[2] == pytest.approx(2.7)


def test_all_rooms_shows_what_the_rooms_have(building):
    """Otherwise a toggle there needs two clicks before anything changes."""
    settings = plan_object(building).house_builder
    settings.rooms[0].floor = False
    assert settings.floor is False
    settings.floor = True
    assert settings.rooms[0].floor and "Floor" in parts(building)

    plan = draw(ELL)
    plan.add_wall((3, 0), (3, 3), 2.7, 0.15)
    plan.add_wall((5, 0), (5, 3), 2.7, 0.15)
    rebuild(building, plan)
    settings.rooms[0].ceiling = False
    assert settings.ceiling and room_records.differs(settings, "ceiling")
    settings.rooms[1].ceiling = False
    assert settings.ceiling is False
    settings.ceiling = True
    assert all(r.ceiling for r in settings.rooms)


def test_windows_go_in_gables(building):
    settings = plan_object(building).house_builder
    settings.roof, settings.roof_pitch = "GABLE", 45
    rebuild(building)
    layout = layout_of(building)
    assert layout.gables
    wall, gable = next(iter(layout.gables.items()))
    centre = max(gable.top, key=lambda p: p[1])[0]
    a, d = layout.start((wall, 0)), layout.direction((wall, 0))
    size = replace(design("WINDOW", "PICTURE"), width=0.4, height=0.4, bottom=2.9)
    point = (a[0] + d[0] * centre, a[1] + d[1] * centre)
    opening_objects.create(building, plan_object(building),
                           Opening(size, point, (-d[1], d[0])), "PICTURE")

    def faces():
        rebuild(building)
        return {name: len(o.data.polygons) for name, o in parts(building).items()}

    flat = faces()
    window = opening_objects.read(opening_objects.objects_of(building)[0])
    assert not place(layout_of(building), [window])[0].problem
    settings.vaulted = True
    assert layout_of(building).gables[wall].open
    vaulted = faces()
    assert vaulted["Walls"] > flat["Walls"]
    settings.roof = "HIP"
    assert not layout_of(building).gables


def test_slopes_are_kept_in_the_plan_object(building):
    rebuild(building, read_plan(plan_object(building)).sloped({0}, 90.0))
    assert [w.slope for w in read_plan(plan_object(building)).walls].count(90) == 1
    assert layout_of(building).gables and not plan_object(building)[ROOF_FAILED]
    # A storey on top takes the roof away, and starts with the same slopes.
    upper = add_storey(building)
    assert not layout_of(building).gables
    assert [w.slope for w in read_plan(plan_object(upper)).walls].count(90) == 1


def test_a_shaped_roof_is_kept_in_the_plan_object(building):
    plan = with_cut(read_plan(plan_object(building)), (2, 0), (2, 4))
    (sheet,) = sheets_of(plan)
    plan = with_heights(plan, sheet, {
        i: 1.2 if p[0] in (0, 4) else 3.8 for i, p in enumerate(sheet.points)})
    rebuild(building, plan, draft=True, roof=True)
    draft = shapes(building)
    rebuild(building, plan)
    assert {n: s[:2] for n, s in draft.items()} == {n: s[:2] for n, s in shapes(building).items()}
    again = read_plan(plan_object(building))
    assert again.tops == pytest.approx(plan.tops) and again.folds == plan.folds
    ridge = 3.8 + plan_object(building).house_builder.roof_thickness
    assert max(v.co.z for v in parts(building)["Roof"].data.vertices) == pytest.approx(ridge)
    # The room follows the roof, whatever its settings say, and so does the collision.
    assert not plan_object(building).house_builder.vaulted
    assert max(v.co.z for v in parts(building)["Ceiling"].data.vertices) == pytest.approx(3.8, abs=0.1)
    hulls = [o for o in with_role(building, "COLLISION") if o["house_builder_part"] == "Walls"
             or o["house_builder_part"] == "ExteriorWalls"]
    assert max(v.co.z for o in hulls for v in o.data.vertices) == pytest.approx(3.8)
    for obj in building.objects:
        assert not obj.data.validate(verbose=True)
    # A storey on top starts straight, on walls that are as high as before.
    upper = add_storey(building)
    assert not read_plan(plan_object(upper)).folds and not read_plan(plan_object(upper)).tops
    assert plan_object(upper).matrix_world.translation.z == pytest.approx(
        2.7 + plan_object(upper).house_builder.floor_thickness)


def shapes(collection):
    """What every part looks like: corners, materials and texture positions."""
    return {name: (sorted(tuple(round(c, 4) for c in v.co) for v in o.data.vertices),
                   [m.name for m in o.data.materials],
                   {l.name: sorted(tuple(round(c, 4) for c in d.uv) for d in l.data)
                    for l in o.data.uv_layers})
            for name, o in parts(collection).items()}


def test_unchanged_parts_keep_their_mesh(building):
    walls, hulls = parts(building)["Walls"].data, with_role(building, "COLLISION")
    plan_object(building).house_builder.roof_pitch = 50
    assert parts(building)["Walls"].data == walls
    assert with_role(building, "COLLISION") != hulls  # The roof has some.
    hulls = with_role(building, "COLLISION")
    plan_object(building).house_builder.crown_size = 0.15
    assert with_role(building, "COLLISION") == hulls
    before = shapes(building)
    walls.vertices[0].co.z += 1  # Edited by hand, so made anew.
    rebuild(building)
    assert shapes(building) == before


def test_roof_draft_shows_the_same_roof(building):
    sloped = read_plan(plan_object(building)).sloped({0}, 60)
    rebuild(building, sloped, draft=True, roof=True)
    draft = shapes(building)
    rebuild(building, sloped)
    full = shapes(building)
    assert {n: s[:2] for n, s in draft.items()} == {n: s[:2] for n, s in full.items()}
    assert all(len(s[2]) == 2 for s in full.values())  # The texture positions are back.


def test_new_material_reaches_unchanged_parts(building):
    roof = parts(building)["Roof"]
    roof.data.materials[0] = bpy.data.materials.new("Other")
    rebuild(building)
    assert parts(building)["Roof"].data.materials[0].name == "homebuilder_Roof_1"


def test_a_room_with_a_roof_of_its_own(building):
    plan = read_plan(plan_object(building))
    for a, b in (((4, 1), (7, 1)), ((7, 1), (7, 3)), ((7, 3), (4, 3))):
        plan.add_wall(a, b, 2.7, 0.15)
    rebuild(building, plan)
    source = plan_object(building)
    settings = source.house_builder
    bpy.context.view_layer.objects.active = source
    settings.room_scope = "ONE"
    settings.active_room = next(i for i, r in enumerate(settings.rooms)
                                if max(p[0] for p in room_records.outline(r)) > 6)
    outline = room_records.outline(settings.rooms[settings.active_room])
    assert bpy.ops.house_builder.own_roof() == {"FINISHED"}
    assert own_roof(source, outline)
    plan = read_plan(source)
    assert len(plan.apart) == 1 and len(sheets_of(plan)) == 2 and plan.folds
    sheet = next(s for s in sheets_of(plan) if s.group)
    rebuild(building, with_heights(plan, sheet, {
        i: p[2] - 1 for i, p in enumerate(sheet.points)}))
    lower = read_plan(source)
    assert min(lower.apart[0].tops.values()) == pytest.approx(1.7)
    assert bpy.ops.house_builder.own_roof() == {"FINISHED"}
    assert not own_roof(source, outline) and not read_plan(source).apart
    # Its ceiling can be level, and other rooms can keep following the roof.
    settings.rooms[0].flat_ceiling = True
    settings.rooms[0].ceiling_height = 2.8
    assert not settings.rooms[1].flat_ceiling


def test_cuts_from_older_files_still_load(building):
    source = plan_object(building)
    source["house_builder_folds"] = "[[[2, 0, 3.5], [2, 4, 3.5]]]"
    plan = read_plan(source)
    assert plan.folds[0].loose == (False, False)
    rebuild(building)
    assert read_plan(source).folds == plan.folds
